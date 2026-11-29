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

from tutor import checks, cluster, config
from tutor.checks import Results, a_real_model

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
    assert a_real_model._trust_bundle_path(template) == "/run/ate/egress-trust-bundle/trust-bundle.pem"
    template["containers"][0]["volumeMounts"] = []
    assert a_real_model._trust_bundle_path(template) is None


def test_model_rule_is_found_only_for_the_right_host():
    host = config.GEMINI_API_HOST
    policy = {"rules": [{"https": {"hostnames": ["example.com"]}}, {"https": {"hostnames": [host]}}]}
    assert a_real_model._model_rule(policy, host) == {"hostnames": [host]}
    assert a_real_model._model_rule({"rules": [{"http": {"hostnames": [host]}}]}, host) is None
    assert a_real_model._model_rule(None, host) is None
    assert isinstance(Results(), list)


def test_a_crashed_actor_is_told_to_revert():
    from tutor.checks import common

    results = Results()
    common.expect_running(results, "carol", {"status": {"state": "ACTOR_STATE_CRASHED"}})
    assert "kubectl ate revert actor carol" in results[0].detail
    results = Results()
    common.expect_running(results, "carol", {"status": {"state": "ACTOR_STATE_SUSPENDED"}})
    assert "revert" not in results[0].detail and "resumes it" in results[0].detail
