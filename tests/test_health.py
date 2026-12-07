# Copyright 2026 The Agent Substrate Authors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""The cluster's health: what counts as a problem, what Fix does, and where the learner is told.

The data below has the shape kubectl reports on a local cluster and on GKE alike.
"""

import json
import re
import subprocess
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from tutor import ai, checks, cluster, config, health
from tutor.app import CLUSTER_WORKS, SESSION_HEADER, create_app
from tutor.checks import Results

HOST = "127.0.0.1:8765"
TOKEN = "launch-token"
NOW = 1_800_000_000.0
CLUSTER_STEP = "your-first-actor/08-first-actor"


def _ago(seconds: float) -> str:
    return datetime.fromtimestamp(NOW - seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pod(name, ready=True, unready_for=0.0, namespace="ate-system", containers=None, owner="ReplicaSet", labels=None, **extra):
    """A pod as kubectl reports it. `containers` maps a container's name to whether it is ready."""
    containers = containers or {"main": ready}
    return {
        "kind": "Pod",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "creationTimestamp": _ago(6 * 86400),
            "labels": labels or {},
            "ownerReferences": [{"kind": owner, "controller": True}] if owner else [],
            **extra.get("metadata", {}),
        },
        "spec": extra.get("spec", {}),
        "status": {
            "phase": extra.get("phase", "Running"),
            "conditions": extra.get("conditions")
            or [{"type": "Ready", "status": "True" if ready else "False", "lastTransitionTime": _ago(unready_for)}],
            "containerStatuses": extra["statuses"]
            if "statuses" in extra
            else [{"name": name_, "ready": ok, "state": {"running": {}}} for name_, ok in containers.items()],
        },
    }


def _node(name="node-1", ready=True, unready_for=0.0):
    return {
        "kind": "Node",
        "metadata": {"name": name, "creationTimestamp": _ago(6 * 86400)},
        "status": {"conditions": [{"type": "Ready", "status": "True" if ready else "False", "lastTransitionTime": _ago(unready_for)}]},
    }


def _healthy():
    return [
        _node(),
        _pod("ate-api-server-87fbcd8df-4hrfb", containers={"api": True, "proxy": True}),
        _pod("atenet-router-6fb965c785-5kfmf", containers={"atenet-router": True, "envoy": True}),
        _pod("atelet-xdqnx", owner="DaemonSet"),
        _pod("postgres-0", owner="StatefulSet"),
        _pod("rustfs-bucket-init-qm8t6", ready=False, owner="Job", phase="Succeeded"),
        _pod("chat-agents-69d9b44bc8-958s2", namespace="tutorial-workers", labels={"ate.dev/worker-pool": "chat-agents"}),
    ]


def _replace(items, name, pod):
    return [pod if (item["metadata"]["name"] == name) else item for item in items]


@pytest.mark.parametrize("mode", ["kind", "gke", "existing"])
def test_a_cluster_with_everything_ready_has_no_problem(mode):
    assert health.judge(mode, _healthy(), NOW) == ([], [])


@pytest.mark.parametrize("mode", ["kind", "gke"])
def test_a_router_that_stays_unready_is_a_problem_a_restart_fixes(mode):
    """What happened after a laptop slept: one of the router's two containers failed its readiness check for days."""
    name = "atenet-router-6fb965c785-5kfmf"
    broken = _pod(name, ready=False, unready_for=2.5 * 86400, containers={"atenet-router": True, "envoy": False})
    problems, settling = health.judge(mode, _replace(_healthy(), name, broken), NOW)
    assert settling == [] and len(problems) == 1
    problem = problems[0]
    assert problem.what == "The router, which carries requests to actors, is not ready."
    assert "container envoy is running but fails its readiness check, for 2 days" in problem.detail and name in problem.detail
    assert problem.action == ["kubectl", "delete", "pod", name, "-n", "ate-system", "--wait=false"]
    assert name in problem.fix and not problem.ends_actors


def test_a_pod_that_only_just_stopped_being_ready_is_starting_not_broken():
    name = "atenet-router-6fb965c785-5kfmf"
    starting = _pod(name, ready=False, unready_for=health.GRACE_SECONDS - 10)
    assert health.judge("kind", _replace(_healthy(), name, starting), NOW) == ([], [f"pod {name}"])
    # A new pod gets longer: it may be pulling its image, or waiting for a node on GKE.
    young = _pod(name, ready=False, unready_for=120, metadata={"creationTimestamp": _ago(120)})
    assert health.judge("gke", _replace(_healthy(), name, young), NOW) == ([], [f"pod {name}"])
    # One whose container keeps crashing will not get better by waiting, however young it is.
    crashing = _pod(
        name,
        ready=False,
        unready_for=20,
        metadata={"creationTimestamp": _ago(20)},
        statuses=[{"name": "envoy", "ready": False, "restartCount": 2, "state": {"waiting": {"reason": "CrashLoopBackOff"}}}],
    )
    problems, settling = health.judge("gke", _replace(_healthy(), name, crashing), NOW)
    assert settling == [] and "container envoy is waiting: CrashLoopBackOff" in problems[0].detail
    old_enough = _pod(name, ready=False, unready_for=400, metadata={"creationTimestamp": _ago(400)})
    assert len(health.judge("gke", _replace(_healthy(), name, old_enough), NOW)[0]) == 1
    # A pod that runs a job is not expected to be ready, and is never restarted.
    job = _pod("rustfs-bucket-init-qm8t6", ready=False, unready_for=3600, owner="Job")
    assert health.judge("kind", _healthy() + [job], NOW) == ([], [])
    # One that is being deleted, as after Fix, is on its way out.
    leaving = _pod(name, ready=False, unready_for=3600, metadata={"deletionTimestamp": _ago(5)})
    assert health.judge("kind", _replace(_healthy(), name, leaving), NOW) == ([], [f"pod {name}, which is being replaced"])


def test_restarting_a_worker_or_the_node_agent_warns_about_running_actors():
    worker = "chat-agents-69d9b44bc8-958s2"
    items = _replace(
        _healthy(),
        worker,
        _pod(worker, ready=False, unready_for=600, namespace="tutorial-workers", labels={"ate.dev/worker-pool": "chat-agents"}),
    )
    items = _replace(items, "atelet-xdqnx", _pod("atelet-xdqnx", ready=False, unready_for=600, owner="DaemonSet"))
    problems, _ = health.judge("gke", items, NOW)
    assert [problem.what for problem in problems] == [
        "The node agent, which saves and restores actors, is not ready.",
        "A worker of pool chat-agents is not ready.",
    ]
    assert all(problem.ends_actors and problem.action for problem in problems)


def test_a_pod_with_no_node_is_not_restarted_and_the_advice_fits_the_cluster():
    """On GKE a worker waits while a node is added. A restart would not help."""
    worker = "chat-agents-69d9b44bc8-958s2"
    waiting = _pod(
        worker,
        ready=False,
        namespace="tutorial-workers",
        labels={"ate.dev/worker-pool": "chat-agents"},
        phase="Pending",
        statuses=[],
        conditions=[{"type": "PodScheduled", "status": "False", "reason": "Unschedulable", "lastTransitionTime": _ago(900)}],
        metadata={"creationTimestamp": _ago(900)},
    )
    for mode, word in (("gke", "new node"), ("kind", "Docker")):
        problems, _ = health.judge(mode, _replace(_healthy(), worker, waiting), NOW)
        assert len(problems) == 1 and "no node with room" in problems[0].detail
        assert problems[0].action == [] and word in problems[0].advice


def test_a_crashing_container_and_a_pod_nobody_owns():
    name = "ate-controller-664cb9d8b-m4hmp"
    crashing = _pod(
        name,
        ready=False,
        unready_for=1200,
        statuses=[{"name": "controller", "ready": False, "state": {"waiting": {"reason": "CrashLoopBackOff"}}}],
    )
    problems, _ = health.judge("kind", _healthy() + [crashing], NOW)
    assert "container controller is waiting: CrashLoopBackOff" in problems[0].detail and problems[0].action
    # Nothing would bring back a pod without an owner, so it is never deleted.
    alone = _pod("debug-shell", ready=False, unready_for=1200, owner=None)
    problems, _ = health.judge("kind", _healthy() + [alone], NOW)
    assert problems[0].what == "Pod debug-shell is not ready." and problems[0].action == [] and problems[0].fix == ""


def test_a_node_that_is_not_ready_and_a_cluster_without_substrate():
    for mode, word in (("gke", "GKE repairs"), ("kind", "Restart Docker"), ("existing", "kubectl describe node")):
        problems, _ = health.judge(mode, _replace_node(_healthy(), _node(ready=False, unready_for=3600)), NOW)
        assert problems[0].what.startswith("A machine of the cluster is not ready") and word in problems[0].advice
        assert problems[0].action == []
    problems, _ = health.judge("existing", [_node(), _pod("coredns-1", namespace="ate-system")], NOW)
    assert [problem.what for problem in problems] == [
        "Substrate's ate-api-server is missing from the cluster.",
        "Substrate's atenet-router is missing from the cluster.",
    ]


def _replace_node(items, node):
    return [node if item["kind"] == "Node" else item for item in items]


# Looking at a cluster, with kubectl and docker replaced ----------------------------


class _Commands:
    """Stands in for kubectl and docker. Answers by the start of the command, and remembers what ran."""

    def __init__(self, answers):
        self.answers = answers
        self.ran = []

    def __call__(self, argv, timeout=30, input=None):
        self.ran.append(argv)
        line = " ".join(argv)
        for start, (code, out) in self.answers.items():
            if line.startswith(start):
                return subprocess.CompletedProcess(argv, code, out if code == 0 else "", "" if code == 0 else out)
        return subprocess.CompletedProcess(argv, 0, json.dumps({"items": []}), "")


def _settings(mode):
    return config.Settings(cluster=mode, gke_project="my-project-123", gke_location="us-west1-c", gke_cluster="substrate-tutorial")


@pytest.fixture
def commands(monkeypatch):
    health.forget()

    def install(answers):
        stand_in = _Commands(answers)
        monkeypatch.setattr(cluster, "run", stand_in)
        return stand_in

    yield install
    health.forget()


def _listing(items):
    return (0, json.dumps({"kind": "List", "items": items}))


def _stamp_now(items):
    """The canned nodes and pods have times relative to NOW. Moves every one of them to the real clock."""
    shift = time.time() - NOW

    def moved(match):
        then = datetime.strptime(match.group(0), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        return datetime.fromtimestamp(then + shift, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    return json.loads(re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", moved, json.dumps(items)))


def _broken_router():
    name = "atenet-router-6fb965c785-5kfmf"
    return _stamp_now(_replace(_healthy(), name, _pod(name, ready=False, unready_for=7200, containers={"atenet-router": True, "envoy": False})))


@pytest.mark.parametrize("mode", ["kind", "gke"])
def test_fix_restarts_the_pod_and_nothing_else(commands, mode):
    ran = commands({"kubectl get nodes,pods": _listing(_broken_router()), "docker inspect -f": (0, "running")})
    found = health.current(_settings(mode))
    assert not found.ok and found.fixable and found.as_dict()["problems"][0]["fix"]
    done = health.fix(_settings(mode))
    assert done == ["Restart pod atenet-router-6fb965c785-5kfmf. Kubernetes starts a new copy in its place."]
    changing = [argv for argv in ran.ran if argv[:2] not in (["kubectl", "get"], ["docker", "inspect"])]
    assert changing == [["kubectl", "delete", "pod", "atenet-router-6fb965c785-5kfmf", "-n", "ate-system", "--wait=false"]]
    # Docker is asked about only for a local cluster.
    assert any(argv[0] == "docker" for argv in ran.ran) == (mode == "kind")


def test_a_cluster_the_learner_brought_is_reported_and_never_changed(commands):
    ran = commands({"kubectl get nodes,pods": _listing(_broken_router())})
    found = health.current(_settings("existing"))
    assert not found.ok and not found.fixable
    assert found.as_dict()["problems"][0]["fix"] == "" and "action" not in found.as_dict()["problems"][0]
    with pytest.raises(health.NotAllowed):
        health.fix(_settings("existing"))
    assert all(argv[:2] == ["kubectl", "get"] for argv in ran.ran)


def test_a_look_is_reused_for_a_few_seconds_and_not_across_clusters(commands):
    ran = commands({"kubectl get nodes,pods": _listing(_stamp_now(_healthy()))})
    health.current(_settings("gke"))
    health.current(_settings("gke"))
    assert sum(argv[:3] == ["kubectl", "get", "nodes,pods"] for argv in ran.ran) == 1
    health.current(_settings("gke"), fresh=True)
    health.current(_settings("kind"))
    assert sum(argv[:3] == ["kubectl", "get", "nodes,pods"] for argv in ran.ran) == 3


def test_a_local_cluster_that_does_not_answer_says_why(commands):
    unreachable = {"kubectl get": (1, "The connection to the server 127.0.0.1:6443 was refused")}
    commands({**unreachable, "docker info": (1, "Cannot connect to the Docker daemon")})
    found = health.current(_settings("kind"), fresh=True)
    assert not found.reachable and found.problems[0].what.startswith("Docker is not running") and not found.fixable
    # Docker runs, and the cluster's container is stopped: Fix starts it.
    ran = commands({**unreachable, "docker info": (0, "27.0"), "docker inspect -f": (0, "exited")})
    found = health.current(_settings("kind"), fresh=True)
    assert found.problems[0].what == "Your cluster is stopped." and found.fixable
    assert health.fix(_settings("kind")) == [f"Start container {health.KIND_NODE_CONTAINER}."]
    assert ["docker", "start", health.KIND_NODE_CONTAINER] in ran.ran
    # So does a paused one, which Fix unpauses, and one that is gone, which only setup brings back.
    commands({"kubectl get nodes,pods": _listing(_stamp_now(_healthy())), "docker inspect -f": (0, "paused")})
    found = health.current(_settings("kind"), fresh=True)
    assert [problem.action for problem in found.problems] == [["docker", "unpause", "kind-registry"]]
    commands({"kubectl get nodes,pods": _listing(_stamp_now(_healthy())), "docker inspect -f": (1, "Error: No such object: kind-registry")})
    found = health.current(_settings("kind"), fresh=True)
    assert "is gone" in found.problems[0].what and not found.fixable and "Delete the cluster" in found.problems[0].advice
    # A stopped registry is found while the cluster itself answers.
    commands({"kubectl get nodes,pods": _listing(_stamp_now(_healthy())), "docker inspect -f {{.State.Status}} kind-registry": (0, "exited")})
    found = health.current(_settings("kind"), fresh=True)
    assert [problem.action for problem in found.problems] == [["docker", "start", "kind-registry"]]


def test_pods_that_could_not_be_read_are_unknown_not_healthy_and_not_missing(commands):
    """The cluster answers, and the question about Substrate's pods fails, as a timeout does."""
    commands({"kubectl get nodes,pods": (1, "request timed out"), "kubectl get nodes": (0, "NAME\nnode-1\n")})
    found = health.current(_settings("gke"), fresh=True)
    assert found.reachable and not found.ok and not found.fixable
    assert [problem.what for problem in found.problems] == ["The cluster answered, but not when asked for part of what the course needs."]
    assert "ate-system" in found.problems[0].detail and "request timed out" in found.problems[0].detail


def test_a_cluster_that_just_came_back_up_is_starting_not_crash_looping():
    """A local cluster whose container was started, or a laptop that woke: the node is ready again
    since a moment ago, every pod on it has restarted, and some crash until what they need is up."""
    node = _node("node-1", ready=True, unready_for=40)  # ready again 40 seconds ago
    router = "atenet-router-6fb965c785-5kfmf"
    api = "ate-api-server-87fbcd8df-4hrfb"
    restarted = _pod(
        router,
        ready=False,
        unready_for=3600,
        statuses=[{"name": "envoy", "ready": False, "restartCount": 3, "state": {"running": {}}}],
        spec={"nodeName": "node-1"},
    )
    crashing_once = _pod(
        api,
        ready=False,
        unready_for=3600,
        statuses=[{"name": "api", "ready": False, "restartCount": 4, "state": {"waiting": {"reason": "CrashLoopBackOff"}}}],
        spec={"nodeName": "node-1"},
    )
    items = _replace(_replace(_replace_node(_healthy(), node), router, restarted), api, crashing_once)
    problems, settling = health.judge("kind", items, NOW)
    assert problems == [] and settling == [f"pod {api}", f"pod {router}"]
    # Once the node has been up for a while, the same pods are a problem.
    items = _replace_node(items, _node("node-1", ready=True, unready_for=health.STARTING_SECONDS + 60))
    problems, settling = health.judge("kind", items, NOW)
    assert settling == [] and len(problems) == 2
    # A pod on another node gets nothing from this one having come up.
    elsewhere = {**crashing_once, "spec": {"nodeName": "node-2"}}
    items = _replace(_replace_node(_healthy(), node), api, elsewhere)
    assert len(health.judge("gke", items, NOW)[0]) == 1


def test_restarts_alone_do_not_make_a_pod_a_problem_at_once():
    """Every restart of the node adds one restart to every pod on it. A young pod that restarted is still starting."""
    name = "atenet-router-6fb965c785-5kfmf"
    young = _pod(
        name,
        ready=False,
        unready_for=30,
        metadata={"creationTimestamp": _ago(30)},
        statuses=[{"name": "envoy", "ready": False, "restartCount": 2, "state": {"running": {}}}],
    )
    assert health.judge("gke", _replace(_healthy(), name, young), NOW) == ([], [f"pod {name}"])


def test_fix_says_what_it_restarts_so_the_page_knows_how_long_to_wait(commands):
    commands({"kubectl get nodes,pods": _listing(_broken_router()), "docker inspect -f": (0, "running")})
    assert [p["restarts"] for p in health.current(_settings("kind"), fresh=True).as_dict()["problems"]] == ["pod"]
    commands({"kubectl get": (1, "connection refused"), "docker info": (0, "27.0"), "docker inspect -f": (0, "exited")})
    assert [p["restarts"] for p in health.current(_settings("kind"), fresh=True).as_dict()["problems"]] == ["container"]


def test_a_registry_that_is_gone_is_not_promised_back_by_setup(commands):
    commands({"kubectl get nodes,pods": _listing(_stamp_now(_healthy())), "docker inspect -f": (1, "Error: No such object: kind-registry")})
    advice = health.current(_settings("kind"), fresh=True).problems[0].advice
    assert "Delete the cluster" in advice and "pushed again" in advice and "keeps the cluster" not in advice


def test_an_evicted_copy_does_not_stand_in_for_a_part_of_substrate():
    dead = _pod("ate-api-server-87fbcd8df-4hrfb", ready=False, phase="Failed")
    problems, _ = health.judge("gke", _replace(_healthy(), "ate-api-server-87fbcd8df-4hrfb", dead), NOW)
    assert [problem.what for problem in problems] == ["Substrate's ate-api-server is missing from the cluster."]


def test_a_gke_cluster_that_does_not_answer_never_asks_docker(commands):
    ran = commands({"kubectl get": (1, "error: gke-gcloud-auth-plugin failed: Reauthentication required")})
    found = health.current(_settings("gke"), fresh=True)
    assert not found.reachable and "sign in again" in found.problems[0].what and "gcloud auth login" in found.problems[0].advice
    ran2 = commands({"kubectl get": (1, "Unable to connect to the server: dial tcp: i/o timeout")})
    found = health.current(_settings("gke"), fresh=True)
    assert found.problems[0].what == "Your cluster does not answer." and not found.fixable
    assert not any(argv[0] == "docker" for argv in ran.ran + ran2.ran)


# Where the learner is told ---------------------------------------------------------


@pytest.fixture
def client():
    app = create_app(TOKEN, {HOST})
    with TestClient(app, base_url=f"http://{HOST}") as test_client:
        test_client.headers[SESSION_HEADER] = test_client.post("/api/session", json={"token": TOKEN}).json()["session"]
        yield test_client


def test_the_page_can_ask_for_the_health_and_for_a_fix(client, commands):
    # Without a cluster there is nothing to report or to fix.
    assert client.get("/api/cluster/health").json()["ok"] is True
    assert client.post("/api/cluster/fix").status_code == 409
    _settings("gke").save()
    ran = commands({"kubectl get nodes,pods": _listing(_broken_router())})
    found = client.get("/api/cluster/health", params={"fresh": "true"}).json()
    assert found["ok"] is False and found["fixable"] is True
    assert found["problems"][0]["what"] == "The router, which carries requests to actors, is not ready."
    assert client.post("/api/cluster/fix").json()["done"][0].startswith("Restart pod atenet-router")
    assert ["kubectl", "delete", "pod", "atenet-router-6fb965c785-5kfmf", "-n", "ate-system", "--wait=false"] in ran.ran
    # The same routes need the session, like every other.
    app = create_app(TOKEN, {HOST})
    with TestClient(app, base_url=f"http://{HOST}") as anonymous:
        assert anonymous.get("/api/cluster/health").status_code == 401
        assert anonymous.post("/api/cluster/fix").status_code == 401
    _settings("existing").save()
    commands({"kubectl get nodes,pods": _listing(_broken_router())})
    assert client.post("/api/cluster/fix").status_code == 409


class _Tutor:
    def __init__(self):
        self.calls = []

    async def generate(self, system, messages):
        self.calls.append((system, messages))
        return "Look at the cluster."


def test_a_failed_check_and_the_tutor_name_the_cluster_first(client, commands, monkeypatch):
    _settings("kind").save()
    failing = Results()
    failing.expect("Actor alice is running", False, "no ready atenet-router pods in ate-system")
    monkeypatch.setattr(checks, "run", lambda name, settings: failing)
    commands({"kubectl get nodes,pods": _listing(_broken_router()), "docker inspect -f": (0, "running")})
    answer = client.post("/api/check", json={"step": CLUSTER_STEP}).json()
    assert answer["passed"] is False
    first = answer["results"][0]
    assert first["label"] == CLUSTER_WORKS and first["ok"] is False
    assert "The router" in first["detail"] and "not with your work" in first["detail"]
    assert answer["results"][1]["label"] == "Actor alice is running"
    # The tutor is told the same, before anything else it reads about the cluster.
    tutor = _Tutor()
    monkeypatch.setattr(ai, "provider_for", lambda settings: tutor)
    client.post("/api/tutor/ask", json={"step": CLUSTER_STEP, "question": "No, something is wrong"})
    system, messages = tutor.calls[0]
    context = messages[-1].text
    assert '<cluster view="health">' in system and "is right as it came" in system
    assert '<cluster view="health">\nThe router, which carries requests to actors, is not ready.' in context
    assert context.index('<cluster view="health">') < context.index('<cluster view="kubectl')
    # On a healthy cluster neither says anything about it.
    commands({"kubectl get nodes,pods": _listing(_stamp_now(_healthy())), "docker inspect -f": (0, "running")})
    answer = client.post("/api/check", json={"step": CLUSTER_STEP}).json()
    assert [result["label"] for result in answer["results"]] == ["Actor alice is running"]
    client.post("/api/tutor/ask", json={"step": CLUSTER_STEP, "question": "And now?"})
    assert '<cluster view="health">' not in tutor.calls[1][1][-1].text


def test_line_numbers_the_tutor_copied_are_taken_out_of_its_answer():
    from tutor.ai import prompts

    answer = "Look at line 125:\n\n```python\n125|         elif self.path == '/state':\n126|             state\n```\nDone."
    assert prompts.clean_answer(answer) == "Look at line 125:\n\n```python\n        elif self.path == '/state':\n            state\n```\nDone."
    # Code that only looks a little like it is left alone, and so is text outside a block.
    for untouched in ("```python\nx = 1| 2\n12| y\n```", "See 12| in the file.", "```console\nkubectl get pods\n```"):
        assert prompts.clean_answer(untouched) == untouched
