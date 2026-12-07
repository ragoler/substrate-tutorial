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



"""Looks at whether the cluster can do its work, and repairs what a restart repairs.

A cluster can break while the learner is away. A laptop sleeps, a container
stops, and one of Substrate's own pods stays unready because nothing restarts
it. The learner then meets an error that has nothing to do with their work.
This module finds such a problem, names it in plain words, and for a cluster
the tutorial created, fixes it.

It works the same way on a local cluster and on GKE: it reads the nodes and
the pods through kubectl. Only the questions about Docker are for a local
cluster.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from . import cluster, config

SYSTEM_NAMESPACE = "ate-system"
KIND_NODE_CONTAINER = f"{config.KIND_CLUSTER_NAME}-control-plane"
KIND_REGISTRY_CONTAINER = "kind-registry"

# A pod that was ready and has not been for less than this is not a problem yet.
GRACE_SECONDS = 90
# A pod this young may still be starting: pulling its image, or waiting for a node on GKE.
# Shorter than the time the page waits after Fix, so a restart that did not help is seen.
STARTING_SECONDS = 150
# What a container that will not come up by waiting reports while it waits.
_FAILING = (
    "CrashLoopBackOff",
    "ImagePullBackOff",
    "ErrImagePull",
    "InvalidImageName",
    "CreateContainerConfigError",
    "CreateContainerError",
    "RunContainerError",
)
# How long one look is good for. The page asks often, and from several places.
_MAX_AGE_SECONDS = 20

# What each of Substrate's parts is, by the start of its pod's name. The first lesson uses the same words.
_PARTS = (
    ("ate-api-server", "The control plane, which `kubectl ate` talks to,"),
    ("atenet-router", "The router, which carries requests to actors,"),
    ("atenet-egress", "The egress gateway, which carries what actors send to the internet,"),
    ("ate-controller", "The controller, which starts and stops workers,"),
    ("atelet", "The node agent, which saves and restores actors,"),
    ("k8s-credential-provider", "The credential provider, which hands the egress gateway its secrets,"),
    ("ate-idp-server", "The identity server"),
    ("postgres", "The control plane's database"),
    ("rustfs", "The snapshot store"),
)
# Without these nothing in the course works. A cluster that has no pod of one is not a Substrate cluster any more.
_ESSENTIAL = ("ate-api-server", "atenet-router")
# Restarting one of these can end the actors that are running.
_HOLDS_ACTORS = ("atelet",)


@dataclass
class Problem:
    # One sentence in plain words: what is wrong.
    what: str
    # Where it is and how long it has lasted, for someone who wants to look.
    detail: str = ""
    # What Fix does about it, as a sentence. Empty when Fix can do nothing.
    fix: str = ""
    # What the learner can do themselves when Fix cannot help.
    advice: str = ""
    # The command Fix runs.
    action: list[str] = field(default_factory=list)
    # Fix may end actors that are running.
    ends_actors: bool = False
    # What Fix restarts: "pod", or "container" for a container of a local cluster. The page gives
    # a cluster whose container was started more time to come back than a single pod.
    restarts: str = ""


@dataclass
class Health:
    # False when the cluster did not answer at all.
    reachable: bool = True
    problems: list[Problem] = field(default_factory=list)
    # Pods that are not ready yet but only just started. Not a problem unless it lasts.
    settling: list[str] = field(default_factory=list)
    # Whether the tutorial may change this cluster. It never changes one the learner brought.
    may_fix: bool = False
    checked: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def fixable(self) -> bool:
        return self.may_fix and any(problem.action for problem in self.problems)

    def as_dict(self) -> dict:
        problems = []
        for problem in self.problems:
            entry = asdict(problem)
            del entry["action"]  # the page shows the sentence; the runner decides the command again when asked to fix
            if not self.may_fix:
                entry["fix"] = ""
            problems.append(entry)
        return {
            "ok": self.ok,
            "reachable": self.reachable,
            "problems": problems,
            "settling": self.settling,
            "fixable": self.fixable,
            "checked": self.checked,
        }

    def text(self) -> str:
        """The problems as plain text, for a check result and for the tutor."""
        return "\n".join(f"{problem.what} {problem.detail}".strip() for problem in self.problems)


# Reading what the cluster reports -------------------------------------------------


def _seconds_since(stamp: str, now: float) -> float:
    try:
        # Kubernetes writes whole seconds and Z. Other tools add fractions or an offset.
        then = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return 0.0
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return max(now - then.timestamp(), 0.0)


def _duration(seconds: float) -> str:
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            count = int(seconds // size)
            return f"{count} {name}{'' if count == 1 else 's'}"
    return "less than a minute"


def _part(namespace: str, pod: dict) -> str:
    name = pod["metadata"]["name"]
    pool = (pod["metadata"].get("labels") or {}).get("ate.dev/worker-pool")
    if pool:
        return f"A worker of pool {pool}"
    if namespace == SYSTEM_NAMESPACE:
        for prefix, words in _PARTS:
            if name.startswith(prefix):
                return words
    return f"Pod {name}"


def _failing(pod: dict) -> bool:
    """True when a container keeps crashing or cannot be started. More time will not make such a pod ready."""
    status = pod.get("status") or {}
    for entry in (status.get("initContainerStatuses") or []) + (status.get("containerStatuses") or []):
        if entry.get("ready"):
            continue
        # Told by what the container reports now. How often it restarted says nothing: every
        # restart of the node adds one, to every pod on it.
        waiting = (entry.get("state") or {}).get("waiting") or {}
        if waiting.get("reason") in _FAILING:
            return True
    return False


def _why_unready(pod: dict) -> tuple[str, bool]:
    """Why a pod is not ready, in a few words, and whether a restart could help."""
    status = pod.get("status") or {}
    for entry in (status.get("initContainerStatuses") or []) + (status.get("containerStatuses") or []):
        if entry.get("ready"):
            continue
        state = entry.get("state") or {}
        if "waiting" in state:
            return f"container {entry['name']} is waiting: {state['waiting'].get('reason', 'no reason given')}", True
        if "running" in state:
            return f"container {entry['name']} is running but fails its readiness check", True
        terminated = state.get("terminated") or {}
        if terminated.get("exitCode") == 0 and entry in (status.get("initContainerStatuses") or []):
            continue  # an init container that finished
        return f"container {entry['name']} stopped ({terminated.get('reason', 'no reason given')})", True
    for condition in status.get("conditions") or []:
        if condition.get("type") == "PodScheduled" and condition.get("status") != "True":
            return "the cluster has no node with room for it", False
    return "its containers have not started", True


def judge(mode: str, items: list[dict], now: float, system_listed: bool = True) -> tuple[list[Problem], list[str]]:
    """Turns the nodes and pods the cluster reports into problems, and pods that are still starting.

    `system_listed` is False when Substrate's own pods could not be read. Their
    absence from the items then says nothing about the cluster.
    """
    problems: list[Problem] = []
    settling: list[str] = []
    system_pods: list[str] = []
    # Nodes that came up a moment ago: a local cluster whose container was started, a laptop that
    # woke, a node GKE replaced. Every pod on such a node is starting again, and some crash once
    # or twice until what they need is up. That is the cluster coming back, not a problem.
    came_up = set()
    for item in items:
        if item.get("kind") == "Node":
            conditions = {c.get("type"): c for c in (item.get("status") or {}).get("conditions") or []}
            ready = conditions.get("Ready") or {}
            since = ready.get("lastTransitionTime") or (item.get("metadata") or {}).get("creationTimestamp")
            if ready.get("status") == "True" and since and _seconds_since(since, now) < STARTING_SECONDS:
                came_up.add((item.get("metadata") or {}).get("name", ""))
    for item in items:
        metadata = item.get("metadata") or {}
        name = metadata.get("name", "")
        status = item.get("status") or {}
        conditions = {c.get("type"): c for c in status.get("conditions") or []}
        ready = conditions.get("Ready") or {}
        if item.get("kind") == "Node":
            if ready.get("status") == "True":
                continue
            lasted = _seconds_since(ready.get("lastTransitionTime") or metadata.get("creationTimestamp"), now)
            if lasted < GRACE_SECONDS:
                settling.append(f"node {name}")
                continue
            advice = (
                "GKE repairs a node by itself. Wait a few minutes and check again."
                if mode == "gke"
                else "Restart Docker. The cluster starts with it."
                if mode == "kind"
                else "Look at the node with: kubectl describe node " + name
            )
            problems.append(
                Problem(
                    "A machine of the cluster is not ready, so the pods on it cannot work.",
                    f"Node {name}, for {_duration(lasted)}.",
                    advice=advice,
                )
            )
            continue
        namespace = metadata.get("namespace", "")
        # A pod that finished, one that was evicted and replaced, and one that runs a job are not expected to be ready.
        owners = metadata.get("ownerReferences") or []
        if status.get("phase") in ("Succeeded", "Failed") or any(owner.get("kind") == "Job" for owner in owners):
            continue
        # Only a pod that can do work counts as a copy of one of Substrate's parts. An evicted one does not.
        if namespace == SYSTEM_NAMESPACE:
            system_pods.append(name)
        if ready.get("status") == "True":
            continue
        if metadata.get("deletionTimestamp"):
            settling.append(f"pod {name}, which is being replaced")
            continue
        lasted = _seconds_since(ready.get("lastTransitionTime") or metadata.get("creationTimestamp"), now)
        age = _seconds_since(metadata.get("creationTimestamp"), now)
        # A pod whose container keeps crashing is a problem at once. Waiting is for one that is still
        # coming up, and for every pod on a node that itself just came up.
        on_new_node = (item.get("spec") or {}).get("nodeName") in came_up
        if on_new_node or (not _failing(item) and (lasted < GRACE_SECONDS or age < STARTING_SECONDS)):
            settling.append(f"pod {name}")
            continue
        why, restart_helps = _why_unready(item)
        part = _part(namespace, item)
        problem = Problem(f"{part} is not ready.", f"Pod {name} in {namespace}: {why}, for {_duration(lasted)}.")
        owned = any(owner.get("controller") for owner in owners)
        if restart_helps and owned:
            is_worker = bool((metadata.get("labels") or {}).get("ate.dev/worker-pool"))
            problem.fix = f"Restart pod {name}. Kubernetes starts a new copy in its place."
            problem.action = ["kubectl", "delete", "pod", name, "-n", namespace, "--wait=false"]
            problem.restarts = "pod"
            problem.ends_actors = is_worker or name.startswith(_HOLDS_ACTORS)
        elif not restart_helps:
            problem.advice = (
                "On GKE a new node can take a few minutes to arrive. Wait and check again."
                if mode == "gke"
                else "Docker may be short of memory or CPU. Give it more in its settings, or stop other containers."
            )
        problems.append(problem)
    if system_listed:
        for prefix in _ESSENTIAL:
            if not any(name.startswith(prefix) for name in system_pods):
                problems.append(
                    Problem(
                        f"Substrate's {prefix} is missing from the cluster.",
                        f"No pod in {SYSTEM_NAMESPACE} has a name that starts with {prefix}.",
                        advice="Substrate is not installed on this cluster, or was removed. Set the cluster up again.",
                    )
                )
    return problems, settling


# Looking -------------------------------------------------------------------------


def _docker(*args: str) -> tuple[bool, str]:
    result = cluster.run(["docker", *args], timeout=15)
    return result.returncode == 0, (result.stdout or result.stderr).strip()


def _container_problem(name: str, what: str, missing: str = "") -> Problem | None:
    """A problem when a container of the local cluster is stopped, paused, or gone.

    `what` says what a stopped or paused container means for the learner, and
    `missing` what a container that no longer exists means. Without `missing`
    a container that does not exist is not reported.
    """
    ok, state = _docker("inspect", "-f", "{{.State.Status}}", name)
    if not ok:
        if missing and "no such" in state.lower():
            return Problem(
                missing,
                f"Docker has no container named {name}.",
                # Setup does not bring the registry back for a cluster that exists: it creates the
                # two together. The images that were pushed went with the container in any case.
                advice=(
                    "Nothing brings the registry back on its own. Delete the cluster from this dialog and set it up "
                    "again. Your files and your progress are kept. What you created on the cluster is not, and your "
                    "images have to be built and pushed again."
                ),
            )
        return None  # Docker did not answer. That is reported where the cluster is found unreachable.
    if state == "paused":
        return Problem(
            what,
            f"Container {name} on this machine is paused.",
            fix=f"Unpause container {name}.",
            action=["docker", "unpause", name],
            restarts="container",
        )
    if state in ("exited", "created", "dead"):
        return Problem(
            what,
            f"Container {name} on this machine is stopped.",
            fix=f"Start container {name}.",
            action=["docker", "start", name],
            restarts="container",
        )
    return None


def _unreachable(mode: str, error: str) -> Problem:
    """The cluster did not answer. Says why, as far as this machine can tell."""
    error = error.strip().splitlines()[-1] if error.strip() else "no answer"
    if mode == "kind":
        running, _ = _docker("info", "--format", "{{.ServerVersion}}")
        if not running:
            return Problem(
                "Docker is not running, and your cluster lives inside Docker.",
                advice="Start Docker. The cluster starts with it, and needs about a minute after that.",
            )
        stopped = _container_problem(KIND_NODE_CONTAINER, "Your cluster is stopped.")
        if stopped:
            return stopped
        return Problem(
            "Your cluster does not answer.",
            f"kubectl says: {error}",
            advice="If Docker started a moment ago, wait a minute and check again.",
        )
    if mode == "gke" and any(word in error.lower() for word in ("gcloud", "reauth", "credential", "token", "unauthorized")):
        return Problem(
            "Google Cloud asks you to sign in again before it lets kubectl reach your cluster.",
            f"kubectl says: {error}",
            advice="Run `gcloud auth login` in a terminal, then check again.",
        )
    return Problem(
        "Your cluster does not answer.",
        f"kubectl says: {error}",
        advice="Check your network connection, and that the cluster still exists.",
    )


def look(settings: config.Settings) -> Health:
    """Asks the cluster how it is. Takes a second or two."""
    mode = settings.cluster
    health = Health(may_fix=mode in ("kind", "gke"), checked=time.time())
    asked = cluster.kubectl("get", "nodes,pods", "-n", SYSTEM_NAMESPACE, "--request-timeout=10s", "-o", "json")
    listed = cluster._parse(asked)
    unread = []
    if not isinstance(listed, dict):
        failed = cluster.kubectl("get", "nodes", "--request-timeout=10s", timeout=20)
        if failed.returncode != 0:
            health.reachable = False
            health.problems.append(_unreachable(mode, cluster.error_text(failed)))
            health.checked = time.time()
            return health
        # The cluster answers, and the question about Substrate's pods failed. That is neither
        # a healthy cluster nor one without Substrate: it is not known.
        listed = None
        unread.append(f"the pods in {SYSTEM_NAMESPACE} ({cluster.error_text(asked) or 'no answer'})")
    items = list((listed or {}).get("items") or [])
    asked = cluster.kubectl("get", "pods", "-n", config.WORKER_NAMESPACE, "--request-timeout=10s", "-o", "json")
    workers = cluster._parse(asked)
    if isinstance(workers, dict):
        items += list(workers.get("items") or [])
    else:
        unread.append(f"the workers in {config.WORKER_NAMESPACE} ({cluster.error_text(asked) or 'no answer'})")
    health.problems, health.settling = judge(mode, items, time.time(), system_listed=listed is not None)
    if unread:
        health.problems.append(
            Problem(
                "The cluster answered, but not when asked for part of what the course needs.",
                f"Could not read {' or '.join(unread)}.",
                advice="This often passes by itself. Check again in a moment.",
            )
        )
    if mode == "kind":
        registry = _container_problem(
            KIND_REGISTRY_CONTAINER,
            "The image registry on this machine is not running, so images cannot be pushed or pulled.",
            missing="The image registry on this machine is gone, so images cannot be pushed or pulled.",
        )
        if registry:
            health.problems.append(registry)
    # Stamped when the look ends. One that took long is then still good for its full time.
    health.checked = time.time()
    return health


_lock = threading.Lock()
_latest: Health | None = None
_latest_cluster = ""


def current(settings: config.Settings, fresh: bool = False) -> Health:
    """The cluster's health, from a look that is at most a few seconds old."""
    global _latest, _latest_cluster
    try:
        # A cluster the learner brought is told from another one by the kubeconfig it was set up with.
        kubeconfig = config.KUBECONFIG.stat().st_mtime_ns
    except OSError:
        kubeconfig = 0
    which = f"{settings.cluster}/{settings.gke_project}/{settings.gke_location}/{settings.gke_cluster}/{kubeconfig}"
    with _lock:
        stale = _latest is None or which != _latest_cluster or time.time() - _latest.checked > _MAX_AGE_SECONDS
        if fresh or stale:
            _latest, _latest_cluster = look(settings), which
        return _latest


def forget() -> None:
    """Drops the remembered look, after the cluster was changed or replaced."""
    global _latest
    with _lock:
        _latest = None


# Fixing --------------------------------------------------------------------------


class NotAllowed(RuntimeError):
    """The tutorial does not change this cluster."""


def fix(settings: config.Settings) -> list[str]:
    """Does what Fix offers for the problems there are right now. Returns what it did, one sentence each."""
    if settings.cluster not in ("kind", "gke"):
        raise NotAllowed("The tutorial did not create this cluster, so it does not change it.")
    health = current(settings, fresh=True)
    done = []
    for problem in health.problems:
        if not problem.action:
            continue
        result = cluster.run(problem.action, timeout=60)
        if result.returncode == 0:
            done.append(problem.fix)
        else:
            done.append(f"Could not do this: {problem.fix} {cluster.error_text(result)}")
    forget()
    return done
