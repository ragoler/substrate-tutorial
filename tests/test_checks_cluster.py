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


"""Checks that read the cluster, tested against canned cluster answers."""

import subprocess

import pytest

from tutor import checks, cluster, config
from tutor.checks import Results, a_real_model, common, your_first_actor

IMAGE = "localhost:5001/chat-agent@sha256:abc"


def _template(golden=None, error=None, selector="chat-agent"):
    status = {}
    if golden:
        status = {"goldenSnapshotStatus": {"goldenTag": {"name": golden}}}
    if error:
        status = {"goldenSnapshotStatus": {"errorMessage": error}}
    return {
        "metadata": {"atespace": config.ATESPACE, "name": config.TEMPLATE_V1},
        "workerSelector": {"matchLabels": {"workload": selector}},
        "containers": [{"name": "agent", "image": IMAGE, "wakeupProbe": {"httpGet": {"path": "/readyz", "port": 80}}}],
        "resources": {"limits": {"cpuMillicores": "250", "memoryBytes": "268435456"}},
        "status": status,
    }


def _worker(label="chat-agent", state="WORKER_STATE_ACTIVE"):
    return {"labels": {"workload": label}, "workerPool": config.POOL_NAME, "status": {"state": state}}


def _run(monkeypatch, template, workers):
    monkeypatch.setattr(cluster, "get_template", lambda name, atespace=config.ATESPACE: template)
    monkeypatch.setattr(cluster, "pushed_image", lambda tag, registry: IMAGE)
    monkeypatch.setattr(cluster, "list_workers", lambda: workers)
    return checks.run("actor_template", config.Settings())


def test_template_with_golden_snapshot_passes(monkeypatch):
    assert _run(monkeypatch, _template(golden="tag-1"), [_worker()]).passed


def test_missing_template_says_how_to_create_it(monkeypatch):
    results = _run(monkeypatch, None, [])
    assert not results.passed and "kubectl ate create actor-template" in results[0].detail


def test_golden_error_is_shown(monkeypatch):
    results = _run(monkeypatch, _template(error="wakeup probe never returned 200"), [_worker()])
    assert "wakeup probe never returned 200" in results[-2].detail


def test_golden_still_building_with_a_matching_worker(monkeypatch):
    results = _run(monkeypatch, _template(), [_worker()])
    golden = next(r for r in results if r.label == "The golden snapshot is built")
    assert not golden.ok and "still building" in golden.detail


def test_golden_waiting_because_no_worker_matches(monkeypatch):
    for workers in ([], [_worker(label="other")], [_worker(state="WORKER_STATE_UNAVAILABLE")]):
        results = _run(monkeypatch, _template(), workers)
        golden = next(r for r in results if r.label == "The golden snapshot is built")
        assert not golden.ok and "No active worker matches" in golden.detail


def test_wrong_image_is_explained(monkeypatch):
    template = _template(golden="tag-1")
    template["containers"][0]["image"] = "localhost:5001/chat-agent@sha256:old"
    results = _run(monkeypatch, template, [_worker()])
    assert not results.passed and "immutable" in results[1].detail


def test_trust_bundle_path_is_found():
    template = {
        "containers": [{"volumeMounts": [{"name": "trust", "mountPath": "/run/ate/egress-trust-bundle/"}]}],
        "volumes": [{"name": "trust", "systemInfo": {"dataSources": [{"trustBundle": {"names": ["egress-mitm.ate.dev"], "path": "trust-bundle.pem"}}]}}],
    }
    assert common.trust_bundle_path(template) == "/run/ate/egress-trust-bundle/trust-bundle.pem"
    template["containers"][0]["volumeMounts"] = []
    assert common.trust_bundle_path(template) is None


def test_model_rule_is_found_only_for_the_right_host():
    host = config.GEMINI_API_HOST
    policy = {"rules": [{"https": {"hostnames": ["example.com"]}}, {"https": {"hostnames": [host]}}]}
    assert common.model_rule(policy, host) == {"hostnames": [host]}
    assert common.model_rule({"rules": [{"http": {"hostnames": [host]}}]}, host) is None
    assert common.model_rule(None, host) is None
    assert isinstance(Results(), list)


def test_a_crashed_actor_is_told_to_revert():
    results = Results()
    common.expect_running(results, "carol", {"status": {"state": "ACTOR_STATE_CRASHED"}})
    assert "kubectl ate revert actor carol" in results[0].detail
    results = Results()
    common.expect_running(results, "carol", {"status": {"state": "ACTOR_STATE_SUSPENDED"}})
    assert "revert" not in results[0].detail and "resumes it" in results[0].detail


# The cluster checks of the first two chapters ------------------------------------


RUNNING = "ACTOR_STATE_RUNNING"
SUSPENDED = "ACTOR_STATE_SUSPENDED"
HISTORY = [{"role": "user", "text": "hello"}, {"role": "agent", "text": "You said: hello"}]


def _actor(name, template=config.TEMPLATE_V1, state=RUNNING, suspended_before=False):
    owner = "SNAPSHOT_OWNER_ACTOR" if suspended_before else "SNAPSHOT_OWNER_TAG"
    return {"metadata": {"name": name}, "actorTemplate": {"name": template}, "status": {"state": state, "snapshots": [{"owner": owner}]}}


@pytest.fixture
def world(monkeypatch):
    """A cluster made of dicts: actors by name, their conversations, policies, and Kubernetes objects."""
    state = {"actors": {}, "histories": {}, "policies": {}, "objects": {}, "templates": {}, "workers": [_worker()], "atespace": True}
    monkeypatch.setattr(cluster, "reachable", lambda: (True, ""))
    monkeypatch.setattr(cluster, "atespace_exists", lambda name: state["atespace"])
    monkeypatch.setattr(cluster, "get_actor", lambda name, atespace=config.ATESPACE: state["actors"].get(name))
    monkeypatch.setattr(cluster, "get_template", lambda name, atespace=config.ATESPACE: state["templates"].get(name))
    monkeypatch.setattr(cluster, "get_egress_policy", lambda name, atespace=config.ATESPACE: state["policies"].get(name))
    monkeypatch.setattr(cluster, "pushed_image", lambda tag, registry: IMAGE)
    monkeypatch.setattr(cluster, "list_workers", lambda: state["workers"])
    # ("get", kind, name, ...) answers with the object of that kind and name.
    monkeypatch.setattr(cluster, "kubectl_json", lambda *args: state["objects"].get((args[1], args[2])))
    monkeypatch.setattr(cluster, "kubectl", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, "chat-agents-abc   0/1   Pending\n", ""))

    def history(name):
        found = state["histories"].get(name)
        return (found, "") if found is not None else (None, "Could not open a proxy to actor " + name + ".")

    # Each module of checks holds its own name for the function that asks a running actor for its history.
    for module in (your_first_actor, a_real_model):
        monkeypatch.setattr(module, "actor_history", history)
    return state


def _failing(results):
    return [r.label for r in results if not r.ok]


def _check(name, settings=None):
    return checks.run(name, settings or config.Settings())


def test_meet_the_cluster_wants_the_atespace(world):
    assert _check("meet_the_cluster").passed
    world["atespace"] = False
    results = _check("meet_the_cluster")
    assert _failing(results) == [f"The atespace {config.ATESPACE} exists"] and "kubectl ate create atespace" in results[-1].detail


def _pool(cpu="1", memory="1Gi", label=config.POOL_LABEL_VALUE):
    return {
        "metadata": {"labels": {config.POOL_LABEL_KEY: label}},
        "spec": {"template": {"resources": {"limits": {"cpu": cpu, "memory": memory}}}},
    }


def _sized(cpu, memory, state="WORKER_STATE_ACTIVE"):
    return {**_worker(state=state), "status": {"state": state, "capacity": {"cpuMillicores": str(cpu), "memoryBytes": str(memory)}}}


def test_worker_pool_wants_a_labelled_pool_with_an_active_worker_that_has_room(world):
    world["objects"][("workerpool", config.POOL_NAME)] = _pool()
    world["workers"] = [_sized(1000, 1006632960)]
    assert _check("worker_pool").passed
    world["objects"][("workerpool", config.POOL_NAME)] = _pool(label="something-else")
    assert _failing(_check("worker_pool")) == [f"The pool carries the label {config.POOL_LABEL_KEY}: {config.POOL_LABEL_VALUE}"]
    world["objects"][("workerpool", config.POOL_NAME)] = _pool()
    # No worker of this pool is active yet: the check shows the pods.
    world["workers"] = [_sized(1000, 1006632960, state="WORKER_STATE_PENDING")]
    results = _check("worker_pool")
    assert _failing(results) == ["At least one worker is active"] and "Pending" in results[-1].detail
    world["workers"] = [_sized(500, 536870912)]
    results = _check("worker_pool")
    assert _failing(results) == ["A worker has room for three agents: 1 CPU and 1Gi of memory"]
    assert "500 millicores" in results[-1].detail
    del world["objects"][("workerpool", config.POOL_NAME)]
    assert _failing(_check("worker_pool")) == [f"WorkerPool {config.POOL_NAME} exists in namespace {config.WORKER_NAMESPACE}"]


def test_worker_pool_accepts_the_new_worker_while_the_old_small_one_is_still_listed(world):
    """After the limits are raised, the worker being replaced can stay listed for a while, and may come first."""
    world["objects"][("workerpool", config.POOL_NAME)] = _pool()
    world["workers"] = [_sized(500, 536870912), _sized(1000, 1006632960)]
    assert _check("worker_pool").passed


def test_first_actor_wants_alice_running_with_a_message_answered(world):
    assert _failing(_check("first_actor")) == ["Actor alice exists"]
    world["actors"]["alice"] = _actor("alice", state=SUSPENDED)
    results = _check("first_actor")
    assert _failing(results) == ["Actor alice is running"] and "through its proxy" in results[-1].detail
    world["actors"]["alice"] = _actor("alice", state="ACTOR_STATE_CRASHED")
    assert "kubectl ate revert actor alice" in _check("first_actor")[-1].detail
    world["actors"]["alice"] = _actor("alice")
    world["histories"]["alice"] = []
    assert _failing(_check("first_actor")) == ["alice has answered at least one message"]
    world["histories"]["alice"] = HISTORY
    assert _check("first_actor").passed
    world["actors"]["alice"] = _actor("alice", template="another-template")
    assert _failing(_check("first_actor")) == [f"alice was created from template {config.TEMPLATE_V1}"]


def test_suspend_and_resume_wants_a_suspend_and_a_conversation_on_both_sides_of_it(world):
    world["actors"]["alice"] = _actor("alice")
    world["histories"]["alice"] = HISTORY * 2
    assert _failing(_check("suspend_and_resume")) == ["alice has been suspended at least once"]
    world["actors"]["alice"] = _actor("alice", suspended_before=True)
    assert _check("suspend_and_resume").passed
    world["histories"]["alice"] = HISTORY
    results = _check("suspend_and_resume")
    assert _failing(results) == ["After the resume, alice still remembers the earlier messages"] and "2 entries" in results[-1].detail
    world["actors"]["alice"] = _actor("alice", state=SUSPENDED, suspended_before=True)
    assert _failing(_check("suspend_and_resume")) == ["Actor alice is running"]


def test_two_users_wants_two_running_actors_with_different_conversations(world):
    world["actors"] = {"alice": _actor("alice"), "bob": _actor("bob")}
    world["histories"] = {"alice": HISTORY, "bob": HISTORY}
    assert _failing(_check("two_users")) == ["alice and bob remember different conversations"]
    world["histories"]["bob"] = [{"role": "user", "text": "I am Bob"}, {"role": "agent", "text": "You said: I am Bob"}]
    assert _check("two_users").passed
    world["actors"]["bob"] = _actor("bob", state=SUSPENDED)
    assert _failing(_check("two_users")) == ["Actor bob is running"]
    del world["actors"]["bob"]
    assert _failing(_check("two_users")) == ["Actor bob exists"]


def _template_v2(bundle=True, env=None):
    template = _template(golden="golden")
    template["metadata"]["name"] = config.TEMPLATE_V2
    container = template["containers"][0]
    container["env"] = [{"name": "SSL_CERT_FILE", "value": "/run/ate/trust/bundle.pem"}] if env is None else env
    if bundle:
        container["volumeMounts"] = [{"name": "trust", "mountPath": "/run/ate/trust"}]
        source = {"trustBundle": {"names": ["egress-mitm.ate.dev"], "path": "bundle.pem"}}
        template["volumes"] = [{"name": "trust", "systemInfo": {"dataSources": [source]}}]
    return template


DENIED = [{"role": "user", "text": "hi"}, {"role": "agent", "text": "[model error] URLError: <urlopen error [Errno -2] Name or service not known>"}]


def test_denied_by_default_wants_the_trust_bundle_no_credential_and_a_failed_call(world):
    world["templates"][config.TEMPLATE_V2] = _template_v2()
    world["actors"]["carol"] = _actor("carol", template=config.TEMPLATE_V2)
    world["histories"]["carol"] = DENIED
    assert _check("denied_by_default").passed
    # The lesson is about the call failing. A conversation without a failure does not show it.
    world["histories"]["carol"] = HISTORY
    assert _failing(_check("denied_by_default")) == ["You sent carol a message and saw the model call fail"]
    world["histories"]["carol"] = DENIED
    world["templates"][config.TEMPLATE_V2] = _template_v2(bundle=False)
    assert _failing(_check("denied_by_default")) == [
        "The template mounts a trust bundle that includes egress-mitm.ate.dev",
        "SSL_CERT_FILE points at the trust bundle file",
    ]
    leaky = [{"name": "SSL_CERT_FILE", "value": "/run/ate/trust/bundle.pem"}, {"name": "GEMINI_API_KEY", "value": "a-key"}]
    world["templates"][config.TEMPLATE_V2] = _template_v2(env=leaky)
    assert _failing(_check("denied_by_default")) == ["The template holds no credential for the model"]
    world["templates"][config.TEMPLATE_V2] = _template_v2()
    world["actors"]["carol"] = _actor("carol")
    assert _failing(_check("denied_by_default")) == [f"carol was created from template {config.TEMPLATE_V2}"]
    del world["templates"][config.TEMPLATE_V2]
    assert _failing(_check("denied_by_default")) == [f"Template {config.TEMPLATE_V2} exists"]


def _settings():
    return config.Settings(model_access="api-key")


def _policy(replace=False):
    https = {"hostnames": [config.GEMINI_API_HOST]}
    if replace:
        https["effects"] = {"replaceHeaders": [{"header": "x-goog-api-key", "prefix": "", "credentialUri": common.CREDENTIAL_URI}]}
    return {"rules": [{"https": https}]}


def _carol_says(world, text):
    world["actors"]["carol"] = _actor("carol", template=config.TEMPLATE_V2, suspended_before=True)
    world["histories"]["carol"] = [{"role": "user", "text": "hi"}] + ([{"role": "agent", "text": text}] if text is not None else [])


@pytest.mark.parametrize(
    "reply, reaches",
    [
        # An answer from Google, which refuses the placeholder: the request arrived.
        ("[model error] HTTP 400: API key not valid. Please pass a valid API key.", True),
        ("[model error] HTTP 401: Request had invalid authentication credentials.", True),
        ("[model error] HTTPError: HTTP Error 403: Forbidden", True),
        ("Hello Ada!", True),
        # No answer from Google.
        ("[model error] URLError: <urlopen error [Errno -2] Name or service not known>", False),
        ("[model error] TimeoutError: timed out", False),
        ("[model error] ConnectionResetError: [Errno 104] Connection reset by peer", False),
        ("[model error] RemoteDisconnected: Remote end closed connection without response", False),
        ("", False),
        (None, False),
    ],
)
def test_egress_policy_wants_an_answer_from_google_not_just_another_error(world, reply, reaches):
    world["policies"]["carol"] = _policy()
    _carol_says(world, reply)
    results = _check("egress_policy", _settings())
    assert results.passed is reaches, [(r.label, r.detail) for r in results if not r.ok]
    if not reaches:
        assert _failing(results) == ["carol's latest reply shows the request now reaches Google"]


def test_egress_policy_wants_a_policy_with_a_rule_for_the_models_host(world):
    _carol_says(world, "Hello Ada!")
    assert _failing(_check("egress_policy", _settings())) == ["carol has an egress policy"]
    world["policies"]["carol"] = {"rules": [{"https": {"hostnames": ["example.com"]}}]}
    assert _failing(_check("egress_policy", _settings())) == [f"The policy has an https rule for {config.GEMINI_API_HOST}"]


def _granted(world, atespace=config.ATESPACE):
    world["objects"][("secret", config.SECRET_NAME)] = {"data": {config.SECRET_KEY: "ZmFrZQ=="}}
    grant = f"policies:\n- atespace: {atespace}\n  allowedNamespaces: [{config.SECRET_NAMESPACE}]\n"
    world["objects"][("configmap", common.GRANT_CONFIGMAP)] = {"data": {"namespace-policy.yaml": grant}}


def test_inject_the_key_wants_the_secret_the_grant_the_header_and_a_real_reply(world):
    _granted(world)
    world["policies"]["carol"] = _policy(replace=True)
    _carol_says(world, "Hello Ada!")
    assert _check("inject_the_key", _settings()).passed
    for reply in ("[model error] HTTP 403: Forbidden", "", None):
        _carol_says(world, reply)
        assert _failing(_check("inject_the_key", _settings())) == ["carol's latest reply comes from the real model"], reply
    _carol_says(world, "Hello Ada!")
    world["policies"]["carol"] = _policy()
    assert _failing(_check("inject_the_key", _settings())) == ["carol's egress policy replaces the x-goog-api-key header with the Secret"]
    world["policies"]["carol"] = _policy(replace=True)
    _granted(world, atespace="another-atespace")
    assert _failing(_check("inject_the_key", _settings())) == [
        f"The credential provider lets atespace {config.ATESPACE} read Secrets in {config.SECRET_NAMESPACE}"
    ]
    _granted(world)
    del world["objects"][("secret", config.SECRET_NAME)]
    assert _failing(_check("inject_the_key", _settings()))[0].startswith(f"Secret {config.SECRET_NAME} in namespace")
    _granted(world)
    world["actors"]["carol"] = _actor("carol", template=config.TEMPLATE_V2)
    assert _failing(_check("inject_the_key", _settings())) == ["carol kept the conversation across a suspend"]
