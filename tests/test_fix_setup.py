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

"""Cluster setup and teardown: what they may touch, and what a setup that stops partway leaves.

Nothing here reaches a cluster, Docker, or Google Cloud. Commands are replaced
by stand-ins, except small local programs that play a setup step.
"""

import asyncio
import json
import os
import re
import stat
import subprocess
import sys
import time

import pytest

from tutor import config, setup
from tutor.config import Settings
from tutor.setup import SetupError, SetupRun, Step, gke, kind

PROJECT = "my-project-123"
IMAGE = "ghcr.io/agent-substrate/substrate/ateworker-gvisor:v1.0.1@sha256:abc"


@pytest.fixture(autouse=True)
def _own_release_directory(monkeypatch):
    """The downloaded release lives in the state directory. Keep the tests away from a real one."""
    monkeypatch.setattr(config, "SUBSTRATE_DIR", config.STATE_DIR / "substrate")


def _done(argv, code=0, out="", err=""):
    return subprocess.CompletedProcess(argv, code, out, err)


def _run(steps):
    """Runs a setup to its end and returns its events."""

    async def scenario():
        run = SetupRun("setup", steps)
        run.start()
        return [event async for event in run.stream()]

    return asyncio.run(scenario())


def _output(events):
    return "".join(event.get("data", "") for event in events)


def _cleanup(steps):
    return next(step.argv for step in steps if step.argv and "cleanup-gcp" in step.argv[0])


def _flag(argv, name):
    return argv[argv.index(name) + 1]


# The image repository ---------------------------------------------------------------


def test_each_gke_cluster_has_an_image_repository_of_its_own():
    """Two clusters in one project and region must not push to one repository that either teardown deletes."""
    names = {
        gke.repository_name("cluster-a", "us-west1-c"),
        gke.repository_name("cluster-b", "us-west1-c"),
        gke.repository_name("cluster-a", "us-west1-b"),
        gke.repository_name(gke.DEFAULT_CLUSTER, gke.DEFAULT_LOCATION),
    }
    assert len(names) == 4 and gke.SHARED_REPOSITORY not in names
    # The longest names the form accepts still give a name Artifact Registry accepts, and distinct ones.
    long_a = gke.repository_name("a" * 40, "northamerica-northeast1-a")
    long_b = gke.repository_name("a" * 40, "northamerica-northeast1-b")
    for name in (*names, long_a, long_b):
        assert re.fullmatch(r"[a-z]([a-z0-9-]{0,61}[a-z0-9])?", name), name
    assert long_a != long_b


def test_gke_setup_creates_saves_and_later_deletes_the_same_repository(monkeypatch):
    monkeypatch.setattr(gke, "worker_image", lambda: IMAGE)
    steps = gke.steps(PROJECT, "us-west1-c", "cluster-a")
    created = next(step.env["ARTIFACT_REGISTRY_REPOSITORY"] for step in steps if "ARTIFACT_REGISTRY_REPOSITORY" in step.env)
    assert created == gke.repository_name("cluster-a", "us-west1-c")
    # Every step that names a repository names the same one.
    assert {step.env["ARTIFACT_REGISTRY_REPOSITORY"] for step in steps if "ARTIFACT_REGISTRY_REPOSITORY" in step.env} == {created}
    steps[-1].action()
    saved = Settings.load()
    # The lessons push to the repository that setup created.
    assert saved.cluster == "gke" and saved.registry == f"us-west1-docker.pkg.dev/{PROJECT}/{created}"
    docker_login = next(step.argv for step in steps if step.argv[:3] == ["gcloud", "auth", "configure-docker"])
    assert docker_login[3] == "us-west1-docker.pkg.dev"

    teardown = gke.teardown_steps(PROJECT, "us-west1-c", "cluster-a")
    argv = _cleanup(teardown)
    assert _flag(argv, "--repository") == created and "--delete-repository" in argv
    # Nothing tells the learner that a shared repository is kept: there is none.
    assert all("shared" not in step.title for step in teardown)


def test_teardown_of_a_cluster_from_before_keeps_the_repository_that_clusters_shared():
    """A cluster set up when all clusters shared one repository: deleting it must not delete that repository."""
    Settings(
        cluster="gke",
        gke_project=PROJECT,
        gke_location="us-west1-c",
        gke_cluster="cluster-a",
        registry=f"us-west1-docker.pkg.dev/{PROJECT}/{gke.SHARED_REPOSITORY}",
    ).save()
    teardown = gke.teardown_steps(PROJECT, "us-west1-c", "cluster-a")
    argv = _cleanup(teardown)
    assert _flag(argv, "--repository") != gke.SHARED_REPOSITORY
    kept = next(step for step in teardown if "shared" in step.title)
    told = kept.action()
    assert gke.SHARED_REPOSITORY in told and "is kept" in told and "--location=us-west1" in told


def test_a_new_gke_setup_forgets_the_registry_of_the_cluster_before(monkeypatch):
    """A setup that stops partway must not leave the earlier cluster's registry looking like this one's."""
    Settings(cluster="gke", registry=f"us-west1-docker.pkg.dev/{PROJECT}/{gke.SHARED_REPOSITORY}", agent_port=9001).save()
    next(step for step in gke.steps(PROJECT, "us-west1-c", "cluster-b") if step.title.startswith("Remember")).action()
    saved = Settings.load()
    assert saved.cluster == "" and saved.registry == "" and saved.gke_cluster == "cluster-b"
    assert saved.agent_port == 9001
    assert all("shared" not in step.title for step in gke.teardown_steps(PROJECT, "us-west1-c", "cluster-b"))


# A cluster the learner brought --------------------------------------------------------


def _existing(monkeypatch, substrate_answers):
    """Stands in for kubectl during an `existing` setup. Returns the kubeconfigs kubectl ate was pointed at."""
    asked_through = []

    def run(argv, **kwargs):
        if argv[:3] == ["kubectl", "config", "view"]:
            return _done(argv, out="apiVersion: v1\nclusters:\n- name: brought-cluster\n")
        if argv[:3] == ["kubectl", "ate", "get"]:
            path = kwargs["env"]["KUBECONFIG"]
            asked_through.append((path, open(path).read(), stat.S_IMODE(os.stat(path).st_mode)))
            return _done(argv, 0, "ATESPACE\n") if substrate_answers else _done(argv, 1, "", "Substrate is not ready")
        raise AssertionError(f"unexpected command {argv}")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(gke, "worker_image", lambda: IMAGE)
    monkeypatch.setattr(gke, "build_cli_step", lambda: Step("Build", action=lambda: "built"))
    monkeypatch.setattr(gke, "clone_substrate_step", lambda: Step("Download", action=lambda: "there"))
    return asked_through


def _a_cluster_the_tutorial_created():
    Settings(cluster="kind", registry=config.KIND_REGISTRY, platform="linux/arm64").save()
    config.KUBECONFIG.write_text("the-kind-cluster")


def test_a_failed_existing_setup_changes_neither_the_kubeconfig_nor_the_settings(monkeypatch):
    """Otherwise the tutorial would hold a kubeconfig for the brought cluster while believing it created it."""
    _a_cluster_the_tutorial_created()
    asked_through = _existing(monkeypatch, substrate_answers=False)
    events = _run(gke.existing_steps("brought-cluster", "us-docker.pkg.dev/my-project/repo", "linux/amd64"))
    assert events[-1] == {"type": "done", "ok": False, "failed": "Check that Substrate answers"}
    assert "Substrate is not ready" in _output(events)
    assert config.KUBECONFIG.read_text() == "the-kind-cluster"
    saved = Settings.load()
    assert (saved.cluster, saved.registry, saved.platform) == ("kind", config.KIND_REGISTRY, "linux/arm64")
    # The question was asked through a file of its own, which only the learner could read, and which is gone.
    (path, text, mode), = asked_through
    assert path != str(config.KUBECONFIG) and "brought-cluster" in text and mode == 0o600
    assert sorted(p.name for p in config.STATE_DIR.iterdir()) == ["kubeconfig", "settings.json"]


def test_a_successful_existing_setup_switches_the_kubeconfig_and_the_settings_together(monkeypatch):
    _a_cluster_the_tutorial_created()
    asked_through = _existing(monkeypatch, substrate_answers=True)
    steps = gke.existing_steps("brought-cluster", "us-docker.pkg.dev/my-project/repo/", "")
    # Up to the last step the tutorial's own kubeconfig is the one from before.
    events = _run(steps[:-1])
    assert events[-1] == {"type": "done", "ok": True}
    assert config.KUBECONFIG.read_text() == "the-kind-cluster" and Settings.load().cluster == "kind"
    assert [path != str(config.KUBECONFIG) and "brought-cluster" in text for path, text, _ in asked_through] == [True]
    assert steps[-1].action().startswith("Copied the context brought-cluster.")
    assert "brought-cluster" in config.KUBECONFIG.read_text()
    assert stat.S_IMODE(config.KUBECONFIG.stat().st_mode) == 0o600
    saved = Settings.load()
    assert (saved.cluster, saved.registry, saved.platform) == ("existing", "us-docker.pkg.dev/my-project/repo", "linux/amd64")
    assert saved.worker_image == IMAGE
    assert sorted(p.name for p in config.STATE_DIR.iterdir()) == ["kubeconfig", "settings.json"]


def test_an_existing_setup_that_cannot_read_the_context_stops_before_anything_else(monkeypatch):
    _a_cluster_the_tutorial_created()
    monkeypatch.setattr(subprocess, "run", lambda argv, **kwargs: _done(argv, 1, "", "error: context was not found"))
    events = _run(gke.existing_steps("no-such-context", "us-docker.pkg.dev/my-project/repo", "linux/amd64"))
    assert events[-1] == {"type": "done", "ok": False, "failed": "Read the kubectl context"}
    assert config.KUBECONFIG.read_text() == "the-kind-cluster" and Settings.load().cluster == "kind"


# Settings saved at the end of a setup --------------------------------------------------


@pytest.mark.parametrize("mode", ["gke", "existing"])
def test_the_last_step_keeps_a_setting_the_learner_saved_while_it_looked_up_the_image(monkeypatch, mode):
    """The image lookup takes up to a minute. The settings must be read after it, not before."""

    def slow_lookup():
        # The learner changes a setting while the lookup runs.
        changed = Settings.load()
        changed.agent_port = 9099
        changed.save()
        return IMAGE

    monkeypatch.setattr(gke, "worker_image", slow_lookup)
    if mode == "gke":
        save = gke.steps(PROJECT, "us-west1-c", "cluster-a")[-1].action
    else:
        save = gke.existing_steps("brought-cluster", "us-docker.pkg.dev/my-project/repo", "linux/amd64")[-1].action
    save()
    saved = Settings.load()
    assert saved.agent_port == 9099 and saved.cluster == mode and saved.worker_image == IMAGE


# The local cluster -------------------------------------------------------------------


def test_kind_setup_points_kubectl_at_the_local_cluster_before_it_installs_anything():
    """The installer installs into the current context, which may be a GKE cluster from an earlier setup."""
    titles = [step.title for step in kind.steps()]
    assert titles.index("Create a local cluster and image registry") < titles.index("Point kubectl at the local cluster") < titles.index("Install Substrate")
    switch = next(step for step in kind.steps() if step.title == "Point kubectl at the local cluster")
    assert switch.argv == ["kubectl", "config", "use-context", f"kind-{config.KIND_CLUSTER_NAME}"]


def test_kind_teardown_fetches_the_release_it_needs_and_finds_what_a_partial_setup_left(monkeypatch):
    titles = [step.title for step in kind.teardown_steps()]
    assert titles == [f"Download Substrate {config.SUBSTRATE_VERSION}", "Delete the local cluster and its registry"]
    listed = "kind-registry\nsome-other-container\nsubstrate-tutorial-control-plane\n"
    monkeypatch.setattr(subprocess, "run", lambda argv, **kwargs: _done(argv, out=listed))
    assert sorted(kind.left_behind()) == ["kind-registry", "substrate-tutorial-control-plane"]
    monkeypatch.setattr(subprocess, "run", lambda argv, **kwargs: _done(argv, out="some-other-container\n"))
    assert kind.left_behind() == []

    def no_docker(argv, **kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(subprocess, "run", no_docker)
    assert kind.left_behind() == []


# Disks ---------------------------------------------------------------------------------


def _volumes(monkeypatch, context):
    volume = {"spec": {"csi": {"driver": "pd.csi.storage.gke.io", "volumeHandle": f"projects/{PROJECT}/zones/us-east1-b/disks/pvc-live"}}}

    def run(argv, **kwargs):
        if argv[:3] == ["kubectl", "config", "view"]:
            return _done(argv, out=context + "\n")
        return _done(argv, out=json.dumps({"items": [volume]}))

    monkeypatch.setattr(gke.subprocess, "run", run)


@pytest.mark.parametrize(
    "context",
    [
        f"gke_{PROJECT}_us-east1-b_my-cluster",  # the same name, alive in another location
        "gke_another-project_us-west1-c_my-cluster",  # the same name in another project
        "kind_my-cluster",  # not a GKE cluster at all
    ],
)
def test_disks_are_noted_only_from_the_very_cluster_being_deleted(monkeypatch, context):
    _volumes(monkeypatch, context)
    note = next(step for step in gke.teardown_steps(PROJECT, "us-west1-c", "my-cluster") if step.title.startswith("Note the disks"))
    assert "no disks were noted" in note.action()
    assert not gke._disks_file().exists()
    # Teardown asks about the location it was given, not about a default one.
    _volumes(monkeypatch, f"gke_{PROJECT}_us-east1-b_my-cluster")
    note = next(step for step in gke.teardown_steps(PROJECT, "us-east1-b", "my-cluster") if step.title.startswith("Note the disks"))
    assert "Noted 1 disk(s)" in note.action()
    assert json.loads(gke._disks_file().read_text()) == [f"projects/{PROJECT}/zones/us-east1-b/disks/pvc-live"]


def test_deleting_disks_survives_a_gcloud_that_is_missing_and_keeps_what_it_could_not_delete(monkeypatch):
    mine = f"projects/{PROJECT}/zones/us-west1-c/disks/pvc-mine"
    theirs = "projects/another-project/zones/us-west1-c/disks/pvc-theirs"
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    gke._disks_file().write_text(json.dumps([mine, theirs, "not-a-disk"]))

    def no_gcloud(argv, **kwargs):
        raise FileNotFoundError("gcloud")

    monkeypatch.setattr(gke.subprocess, "run", no_gcloud)
    with pytest.raises(SetupError, match="pvc-mine: could not be read"):
        gke._delete_disks(PROJECT)
    # Both are still on record: the one that failed, and the one that belongs to another project's teardown.
    assert json.loads(gke._disks_file().read_text()) == [mine, theirs]

    monkeypatch.setattr(gke.subprocess, "run", lambda argv, **kwargs: _done(argv, out="{}"))
    assert "pvc-mine: deleted" in gke._delete_disks(PROJECT)
    assert json.loads(gke._disks_file().read_text()) == [theirs]


# The form, the tools, and what must be installed -----------------------------------------


def test_locations_with_two_digits_are_zones_and_regions_like_any_other():
    assert gke.validate(PROJECT, "europe-west12-b", "c")[1] == "europe-west12-b"
    assert gke.region_of("europe-west10-a") == "europe-west10" and gke.region_of("europe-west10") == "europe-west10"
    assert gke.registry_of(PROJECT, "europe-west10-a", "c").startswith("europe-west10-docker.pkg.dev/")
    for wrong in ("europe-west", "us-west1-cc", "us west1", "us-west1-c;rm"):
        with pytest.raises(ValueError):
            gke.validate(PROJECT, wrong, "c")


def test_the_gke_tools_are_kept_in_the_state_directory_of_the_moment(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "elsewhere")
    assert gke.tools_dir() == tmp_path / "elsewhere" / "substrate-gke"
    bootstrap = next(step.argv for step in gke.steps(PROJECT, "us-west1-c", "c") if "bootstrap" in step.argv)
    assert str(tmp_path / "elsewhere") in bootstrap[2]


def _tools(monkeypatch, answers):
    """Stands in for the tools preflight asks. `answers` maps the start of a command to (exit code, output)."""
    asked = []

    def run(argv, **kwargs):
        asked.append(argv)
        line = " ".join(argv)
        for start, answer in answers.items():
            if line.startswith(start):
                if isinstance(answer, Exception):
                    raise answer
                return _done(argv, answer[0], answer[1], answer[1] if answer[0] else "")
        return _done(argv, out="1.0")

    monkeypatch.setattr(setup.subprocess, "run", run)
    monkeypatch.setattr(setup.shutil, "which", lambda name: f"/usr/bin/{name}")
    return asked


@pytest.mark.parametrize("module", [kind, gke])
def test_preflight_asks_for_docker_buildx(monkeypatch, module):
    """The checks ask the registry through buildx. Without it no pushed image is ever found."""
    _tools(monkeypatch, {"docker buildx version": (1, "docker: 'buildx' is not a docker command.")})
    checks = {check.name: check for check in module.preflight()}
    assert checks["docker"].ok and not checks["docker buildx"].ok
    assert "buildx" in checks["docker buildx"].fix and "not a docker command" in checks["docker buildx"].detail
    _tools(monkeypatch, {})
    assert all(check.ok for check in module.preflight())
    # With Docker itself missing there is one complaint, not two.
    _tools(monkeypatch, {"docker info": (1, "Cannot connect to the Docker daemon")})
    names = [check.name for check in module.preflight() if not check.ok]
    assert names == ["docker"]


def test_kind_preflight_survives_a_docker_that_stops_answering_between_two_questions(monkeypatch):
    _tools(monkeypatch, {"docker info --format {{.MemTotal}}": subprocess.TimeoutExpired(["docker"], 20)})
    checks = {check.name: check for check in kind.preflight()}
    assert checks["docker"].ok
    _tools(monkeypatch, {"docker info --format {{.MemTotal}}": (0, "2000000000")})
    assert not {check.name: check for check in kind.preflight()}["docker"].ok


# Downloading the release ------------------------------------------------------------------


def test_a_download_that_stopped_partway_is_started_again(monkeypatch):
    """git refuses to clone into a directory it left half full, which no later setup could get past."""
    target = config.SUBSTRATE_DIR
    (target / ".git").mkdir(parents=True)
    (target / "leftover").write_text("half a clone")
    cloned = []

    def run(argv, **kwargs):
        cloned.append(argv)
        assert not target.exists(), "the half clone must be gone before git clones"
        target.mkdir()
        (target / "go.mod").write_text("module example\n")
        return _done(argv)

    monkeypatch.setattr(setup.subprocess, "run", run)
    step = setup.clone_substrate_step()
    assert "Downloaded" in step.action()
    assert cloned == [["git", "clone", "--depth", "1", "--branch", config.SUBSTRATE_VERSION, config.SUBSTRATE_REPO, str(target)]]
    # With the release there, nothing is fetched again.
    assert step.action() == "Already downloaded." and len(cloned) == 1


def test_a_download_that_fails_says_why(monkeypatch):
    monkeypatch.setattr(setup.subprocess, "run", lambda argv, **kwargs: _done(argv, 128, "", "fatal: unable to access"))
    events = _run([setup.clone_substrate_step(), Step("never runs", action=lambda: "x")])
    assert events[-1]["ok"] is False and "fatal: unable to access" in _output(events)


# Running and stopping a setup ---------------------------------------------------------------


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_cancelling_a_setup_ends_its_command_and_what_that_started_even_if_they_ignore_a_request_to_stop(tmp_path):
    pids = tmp_path / "pids"
    stubborn = (
        "import os, signal, subprocess, sys, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)'])\n"
        f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{child.pid}}')\n"
        "print('started', flush=True)\n"
        "time.sleep(120)\n"
    )

    async def scenario():
        run = SetupRun("setup", [Step("stubborn", argv=[sys.executable, "-c", stubborn])])
        run.start()
        async for event in run.stream():
            # The command's own line, not the echo of the command, which holds the same word.
            if event.get("data", "").startswith("started"):
                break
        began = time.monotonic()
        await run.cancel()
        return run, time.monotonic() - began

    old = setup._TERMINATE_SECONDS
    setup._TERMINATE_SECONDS = 0.5
    try:
        run, took = asyncio.run(scenario())
    finally:
        setup._TERMINATE_SECONDS = old
    parent, child = (int(pid) for pid in pids.read_text().split())
    try:
        # cancel() returned only once the command was gone, and it did not wait out the two minutes.
        assert not _alive(parent) and took < 10
        deadline = time.monotonic() + 3
        while _alive(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _alive(child)
        assert not run.running
    finally:
        for pid in (parent, child):
            if _alive(pid):
                os.kill(pid, 9)


def test_the_last_bytes_of_a_commands_output_are_shown_even_when_they_end_mid_character():
    cut_short = "import sys; sys.stdout.buffer.write(b'caf\\xc3\\xa9 ok \\xe2\\x82')"
    events = _run([Step("prints", argv=[sys.executable, "-c", cut_short])])
    assert events[-1] == {"type": "done", "ok": True}
    assert "café ok �" in _output(events)


# Before a GKE setup creates anything ---------------------------------------------------


def _google(monkeypatch, clusters="", billing="True", list_error=""):
    """Stands in for gcloud. `clusters` is what `clusters list` prints: one "name<TAB>location" per line."""
    asked = []

    def fake(args, timeout):
        asked.append(args)
        if args[:3] == ["container", "clusters", "list"]:
            return _done(["gcloud", *args], 1 if list_error else 0, clusters, list_error)
        if args[:3] == ["billing", "projects", "describe"]:
            return _done(["gcloud", *args], 0 if billing else 1, billing, "" if billing else "permission denied")
        raise AssertionError(f"unexpected gcloud call: {args}")

    monkeypatch.setattr(gke, "_gcloud", fake)
    return asked


def _first(project="my-project-123", location="us-west1-c", cluster="substrate-tutorial"):
    step = gke.steps(project, location, cluster)[0]
    assert step.title == "Check the project and the cluster's name"
    return step.action


def test_gke_setup_refuses_a_cluster_that_already_exists_and_is_not_the_tutorials(monkeypatch):
    """The installer installs onto a cluster that exists, and Delete would later remove it."""
    _google(monkeypatch, clusters="substrate-tutorial\tus-west1-c\n")
    with pytest.raises(SetupError, match="already exists in project my-project-123, in us-west1-c"):
        _first()()
    # Nothing was recorded, so the page offers no Delete for that cluster.
    assert Settings.load().gke_cluster == ""
    # The same name in another location is refused too, also when the tutorial has one of that name here.
    Settings(gke_project="my-project-123", gke_location="us-west1-c", gke_cluster="substrate-tutorial").save()
    _google(monkeypatch, clusters="substrate-tutorial\tus-east1-b\n")
    with pytest.raises(SetupError, match="in us-east1-b"):
        _first()()


def test_gke_setup_goes_on_with_a_free_name_and_with_its_own_unfinished_cluster(monkeypatch):
    asked = _google(monkeypatch)
    assert "No other cluster is named substrate-tutorial" in _first()()
    assert ["--project", "my-project-123"] == asked[0][3:5] and "--filter=name=substrate-tutorial" in asked[0]
    # A name that only looks alike is another cluster.
    _google(monkeypatch, clusters="substrate-tutorial-2\tus-west1-c\nSubstrate-Tutorial\tus-west1-c\n")
    assert "No other cluster" in _first()()
    # A setup of the tutorial's own that stopped partway recorded the cluster, and may be continued.
    Settings(gke_project="my-project-123", gke_location="us-west1-c", gke_cluster="substrate-tutorial").save()
    _google(monkeypatch, clusters="substrate-tutorial\tus-west1-c\n")
    assert "is continued" in _first()()


def test_the_check_comes_before_anything_is_recorded_or_created():
    titles = [step.title for step in gke.steps("my-project-123", "us-west1-c", "substrate-tutorial")]
    assert titles.index("Check the project and the cluster's name") == 0
    assert titles.index("Remember what is about to be created") == 1


def test_gke_setup_refuses_a_project_without_billing_and_goes_on_when_it_cannot_tell(monkeypatch):
    _google(monkeypatch, billing="False")
    with pytest.raises(SetupError, match="Billing is not enabled"):
        _first()()
    _google(monkeypatch, billing="")
    assert "could not be read" in _first()()


def test_a_project_that_never_used_gke_has_no_clusters_and_other_failures_stop_the_setup(monkeypatch):
    _google(monkeypatch, list_error="ERROR: Kubernetes Engine API has not been used in project my-project-123 before or it is disabled. SERVICE_DISABLED")
    assert "No other cluster" in _first()()
    _google(monkeypatch, list_error="ERROR: (gcloud.container.clusters.list) You do not have permission")
    with pytest.raises(SetupError, match="Could not ask Google Cloud"):
        _first()()


def test_a_new_gke_cluster_goes_into_a_zone_and_an_older_one_in_a_region_can_still_be_deleted():
    with pytest.raises(ValueError, match="Choose a zone"):
        gke.steps("my-project-123", "us-west1", "substrate-tutorial")
    with pytest.raises(ValueError, match="Choose a zone"):
        gke.steps("my-project-123", "europe-west12", "substrate-tutorial")
    assert gke.steps("my-project-123", "europe-west12-a", "substrate-tutorial")
    # Teardown takes the location that was saved, whatever it is.
    assert gke.teardown_steps("my-project-123", "us-west1", "substrate-tutorial")
