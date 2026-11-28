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


"""Guard rails and robustness: redaction, the workspace, the console rules, and setup runs."""

import asyncio
import os
import subprocess

import pytest

from tutor import checks, cluster, config, environment, runner, workspace
from tutor.checks import beginner
from tutor.setup import SetupError, SetupRun, Step


def test_a_credential_split_across_two_reads_is_still_redacted():
    config.save_gemini_api_key("abcdefgh-secret-key")
    cleaner = environment.StreamCleaner()
    shown = cleaner.feed("the key is abcdefgh-se") + cleaner.feed("cret-key and that is all\n") + cleaner.flush()
    assert "abcdefgh" not in shown and shown == "the key is <redacted> and that is all\n"
    # Ordinary output is not held back.
    assert cleaner.feed("Step 1/5 : FROM python\n") == "Step 1/5 : FROM python\n"
    # A tail that only looks like the start of the key comes out at the end.
    assert cleaner.feed("ends with abc") == "ends with "
    assert cleaner.flush() == "abc"


def test_commands_do_not_inherit_credentials(monkeypatch):
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "VERTEX_ACCESS_TOKEN", "TUTOR_API_KEY"):
        monkeypatch.setenv(name, "from-the-shell")
    env = environment.command_env({"PORT": "1"})
    assert not {"GEMINI_API_KEY", "GOOGLE_API_KEY", "VERTEX_ACCESS_TOKEN", "TUTOR_API_KEY"} & env.keys()
    assert env["PORT"] == "1" and env["KUBECONFIG"] == str(config.KUBECONFIG)


def test_workspace_refuses_links_and_odd_names(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    (config.WORKSPACE_DIR / "link.txt").symlink_to(outside)
    with pytest.raises(workspace.WorkspaceError):
        workspace.read("link.txt")
    with pytest.raises(workspace.WorkspaceError):
        workspace.write("link.txt", "overwritten")
    assert outside.read_text() == "private" and "link.txt" not in workspace.list_files()
    for name in ("agent.py\n", "../x", "a/b", ".env", ""):
        with pytest.raises(workspace.WorkspaceError):
            workspace.path_for(name)


def test_a_check_that_breaks_is_a_failed_result(monkeypatch):
    def broken(settings):
        raise RuntimeError("the cluster said something odd")

    monkeypatch.setitem(checks._registry, "meet_the_cluster", broken)
    results = checks.run("meet_the_cluster", config.Settings())
    assert not results.passed and "the cluster said something odd" in results[0].detail


def test_kubectl_stays_on_the_tutorial_cluster_and_out_of_interactive_mode():
    for refused in (
        "kubectl --context other get pods",
        "kubectl get pods --kubeconfig=/tmp/other",
        "kubectl get pods --server https://example.com",
        "kubectl exec -ti pod -- sh",
        "kubectl exec --stdin pod -- sh",
        "kubectl edit configmap x",
    ):
        with pytest.raises(runner.CommandError):
            runner.parse(refused)
    for background in (
        "kubectl get pods -w",
        "kubectl get pods --watch=true",
        "kubectl logs pod --follow=true",
        "kubectl port-forward svc/x 9000:80",
        "kubectl ate proxy actor alice -a tutorial",
    ):
        assert runner.parse(background).background, background
    for foreground in ("kubectl apply -f workerpool.yaml", "kubectl get pods -n tutorial-workers", "kubectl ate logs actor alice -a tutorial"):
        assert not runner.parse(foreground).background, foreground
    with pytest.raises(runner.CommandError):
        runner.parse("curl -v -H @agent.py localhost:8000")


def test_pushed_means_the_registry_has_it(monkeypatch):
    digest = f"localhost:5001/{config.IMAGE_NAME}@sha256:abc"
    registry_has_it = {"value": False}

    def fake_run(argv, timeout=30):
        if argv[:2] == ["docker", "inspect"]:
            return subprocess.CompletedProcess(argv, 0, f'["{digest}"]', "")
        if argv[:3] == ["docker", "buildx", "imagetools"]:
            return subprocess.CompletedProcess(argv, 0 if registry_has_it["value"] else 1, "", "")
        raise AssertionError(argv)

    monkeypatch.setattr(cluster, "run", fake_run)
    cluster._in_registry.clear()
    # Docker knows a digest right after a build. That alone is not a push.
    assert cluster.local_image("v1", "localhost:5001") == digest
    assert cluster.pushed_image("v1", "localhost:5001") is None
    registry_has_it["value"] = True
    assert cluster.pushed_image("v1", "localhost:5001") == digest


def test_dockerfile_may_copy_the_whole_directory(monkeypatch):
    monkeypatch.setattr(cluster, "run", lambda argv, timeout=30: subprocess.CompletedProcess(argv, 0, "x", ""))
    monkeypatch.setattr(cluster, "pushed_image", lambda tag, registry: "r/chat-agent@sha256:1")
    workspace.write("Dockerfile", 'FROM python:3.13-slim\nWORKDIR /app\nCOPY . .\nCMD ["python", "agent.py"]\n')
    assert checks.run("package_it", config.Settings()).passed
    workspace.write("Dockerfile", 'FROM python:3.13-slim\nCMD ["python", "agent.py"]\n')
    assert not checks.run("package_it", config.Settings()).passed


def test_a_small_worker_is_caught_before_it_blocks_later_steps(monkeypatch):
    pool = {"metadata": {"labels": {"workload": "chat-agent"}}, "spec": {"template": {"resources": {"limits": {"cpu": "1", "memory": "512Mi"}}}}}
    monkeypatch.setattr(cluster, "kubectl_json", lambda *args: pool)

    def worker(memory):
        return [{"workerPool": config.POOL_NAME, "status": {"state": "WORKER_STATE_ACTIVE", "capacity": {"cpuMillicores": "1000", "memoryBytes": str(memory)}}}]

    monkeypatch.setattr(cluster, "list_workers", lambda: worker(480 * 1024 * 1024))
    results = checks.run("worker_pool", config.Settings())
    assert not results.passed and "room for three agents" in results[-1].label
    monkeypatch.setattr(cluster, "list_workers", lambda: worker(1006632960))
    assert checks.run("worker_pool", config.Settings()).passed


def test_grant_check_survives_an_unexpected_configmap(monkeypatch):
    def fake_json(*args):
        if "configmap" in args:
            return {"data": {"namespace-policy.yaml": "- just\n- a list\n"}}
        return None

    monkeypatch.setattr(cluster, "kubectl_json", fake_json)
    monkeypatch.setattr(cluster, "get_egress_policy", lambda actor, atespace=config.ATESPACE: None)
    monkeypatch.setattr(cluster, "get_actor", lambda name, atespace=config.ATESPACE: None)
    results = checks.run("inject_the_key", config.Settings())
    assert not results.passed and all(r.label != "The check ran to the end" for r in results)
    assert beginner.CREDENTIAL_URI.endswith(f"/{config.SECRET_NAMESPACE}/{config.SECRET_NAME}/{config.SECRET_KEY}")


def _collect(run):
    async def gather():
        return [event async for event in run.stream()]

    return gather()


def test_a_setup_run_can_be_followed_again_from_the_start():
    async def scenario():
        run = SetupRun("setup", [Step("one", action=lambda: "did one"), Step("two", argv=["sh", "-c", "echo two; exit 0"])])
        run.start()
        first = await _collect(run)
        second = await _collect(run)  # a reopened page reads the same events
        return run, first, second

    run, first, second = asyncio.run(scenario())
    assert first == second and not run.running
    assert [e["title"] for e in first if e["type"] == "step"] == ["one", "two"]
    assert first[-1] == {"type": "done", "ok": True}
    assert "did one" in "".join(e.get("data", "") for e in first)


def test_a_setup_run_stops_at_the_first_failure_and_always_finishes():
    def boom():
        raise SetupError("could not reach the registry")

    def surprise():
        raise subprocess.TimeoutExpired(["kubectl"], 30)

    async def scenario(steps):
        run = SetupRun("setup", steps)
        run.start()
        return await _collect(run)

    events = asyncio.run(scenario([Step("fails", action=boom), Step("never runs", action=lambda: "x")]))
    assert events[-1] == {"type": "done", "ok": False, "failed": "fails"}
    assert "could not reach the registry" in "".join(e.get("data", "") for e in events)
    assert all(e.get("title") != "never runs" for e in events)
    events = asyncio.run(scenario([Step("times out", action=surprise)]))
    assert events[-1] == {"type": "done", "ok": False, "failed": "times out"}
    events = asyncio.run(scenario([Step("exits 3", argv=["sh", "-c", "exit 3"])]))
    assert events[-1]["ok"] is False and os.path.basename("x") == "x"


def _fake_gcloud_and_kubectl(monkeypatch, volumes, disks):
    """Stands in for kubectl and gcloud. disks maps a disk name to its users; deleting removes the entry."""
    import json
    from tutor.setup import gke

    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        done = lambda code=0, out="", err="": subprocess.CompletedProcess(argv, code, out, err)
        if argv[:3] == ["kubectl", "config", "view"]:
            return done(out="gke_my-project-123_us-west1-c_my-cluster")
        if argv[:3] == ["kubectl", "get", "persistentvolumes"]:
            return done(out=json.dumps({"items": volumes}))
        name = argv[4]
        if argv[:4] == ["gcloud", "compute", "disks", "describe"]:
            if name not in disks:
                return done(1, err=f"The resource '{name}' was not found")
            return done(out=json.dumps({"users": disks[name]} if disks[name] else {}))
        if argv[:4] == ["gcloud", "compute", "disks", "delete"]:
            del disks[name]
            return done()
        raise AssertionError(f"unexpected command {argv}")

    monkeypatch.setattr(gke.subprocess, "run", run)
    return calls


def _volume(handle, driver="pd.csi.storage.gke.io"):
    return {"spec": {"csi": {"driver": driver, "volumeHandle": handle}}}


def test_gke_teardown_deletes_the_disks_the_cluster_leaves_behind(monkeypatch):
    from tutor.setup import gke

    volumes = [
        _volume("projects/my-project-123/zones/us-west1-c/disks/pvc-postgres"),
        _volume("projects/my-project-123/zones/us-west1-c/disks/pvc-in-use"),
        _volume("projects/my-project-123/zones/us-west1-c/disks/pvc-gone"),
        _volume("projects/another-project/zones/us-west1-c/disks/pvc-foreign"),
        _volume("some-share", driver="filestore.csi.storage.gke.io"),
    ]
    disks = {"pvc-postgres": [], "pvc-in-use": ["instances/vm-1"], "pvc-unrelated": []}
    calls = _fake_gcloud_and_kubectl(monkeypatch, volumes, disks)

    assert "Noted 3 disk(s)" in gke._record_disks("my-project-123", "my-cluster")
    report = gke._delete_disks("my-project-123")

    assert "pvc-postgres: deleted" in report and "pvc-gone: already deleted" in report
    assert "pvc-in-use: attached to a machine, left alone" in report
    # Only the cluster's own unattached disk is deleted, in its zone and project.
    assert disks == {"pvc-in-use": ["instances/vm-1"], "pvc-unrelated": []}
    deletes = [argv for argv in calls if argv[3] == "delete"]
    assert deletes == [["gcloud", "compute", "disks", "delete", "pvc-postgres", "--zone", "us-west1-c", "--project", "my-project-123", "--quiet"]]
    assert not gke._disks_file().exists()


def test_gke_teardown_ignores_a_kubeconfig_for_another_cluster(monkeypatch):
    from tutor.setup import gke

    disks = {"pvc-postgres": []}
    _fake_gcloud_and_kubectl(monkeypatch, [_volume("projects/my-project-123/zones/us-west1-c/disks/pvc-postgres")], disks)

    assert "no disks were noted" in gke._record_disks("my-project-123", "a-different-cluster")
    assert gke._delete_disks("my-project-123") == "No disks to delete."
    assert disks == {"pvc-postgres": []}


def test_gke_teardown_remembers_disks_it_could_not_delete(monkeypatch):
    from tutor.setup import gke

    handle = "projects/my-project-123/zones/us-west1-c/disks/pvc-postgres"
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    gke._disks_file().write_text(f'["{handle}"]')
    monkeypatch.setattr(gke.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "permission denied"))

    with pytest.raises(SetupError, match="pvc-postgres: could not be read"):
        gke._delete_disks("my-project-123")
    assert handle in gke._disks_file().read_text()
    titles = [step.title for step in gke.teardown_steps("my-project-123", "us-west1-c", "my-cluster")]
    assert titles.index("Note the disks behind the cluster's volumes") < titles.index("Delete the cluster, its buckets, and the image repository") < titles.index("Delete the disks the cluster left behind")
