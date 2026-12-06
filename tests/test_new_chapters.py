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
"""The chapters after "A real model": their checks, against canned cluster answers and a stand-in for kubectl."""

import json
import subprocess
import time

import pytest

from tutor import checks, cluster, config, lessons, modelaccess, runner, workspace
from tutor.checks import common, save_points_and_copies, state_that_lasts
from tutor.localapp import FrontDoor

STATE = "state-that-lasts"
SAVE = "save-points-and-copies"
DOOR = "a-front-door"
IMAGE = "localhost:5001/chat-agent@sha256:abc"
IMAGE_V3 = "localhost:5001/chat-agent@sha256:def"
RUNNING = "ACTOR_STATE_RUNNING"
SUSPENDED = "ACTOR_STATE_SUSPENDED"


def _host():
    return modelaccess.resolve(config.Settings()).host


def _template(name, fidelity="SNAPSHOT_FIDELITY_MEMORY", name_file=False, image=IMAGE):
    """A template as Substrate reports it, with the volumes the later chapters add."""
    mounts = [{"name": "data", "mountPath": config.DATA_MOUNT}]
    volumes = [{"name": "data", "durableDir": {}}]
    env = [{"name": "DATA_DIR", "value": config.DATA_MOUNT}]
    if name_file:
        mounts.append({"name": "actor", "mountPath": config.ACTOR_INFO_DIR})
        item = {"field": "ACTOR_METADATA_FIELD_NAME", "path": config.ACTOR_NAME_FILE}
        volumes.append({"name": "actor", "systemInfo": {"dataSources": [{"actorMetadata": {"items": [item]}}]}})
        env.append({"name": "ACTOR_NAME_FILE", "value": f"{config.ACTOR_INFO_DIR}/{config.ACTOR_NAME_FILE}"})
    return {
        "metadata": {"atespace": config.ATESPACE, "name": name, "uid": f"uid-of-{name}"},
        "workerSelector": {"matchLabels": {"workload": "chat-agent"}},
        "containers": [
            {"name": "agent", "image": image, "env": env, "volumeMounts": mounts, "wakeupProbe": {"httpGet": {"path": "/readyz", "port": 80}}}
        ],
        "volumes": volumes,
        "snapshotConfig": {"preferredFidelity": fidelity},
        "status": {"goldenSnapshotStatus": {"goldenTag": {"name": "golden"}}},
    }


def _actor(name, template, state=RUNNING, own_snapshot=True, tag="", uid=""):
    actor = {
        "metadata": {"name": name, "uid": uid or f"uid-of-{name}"},
        "actorTemplate": {"atespace": config.ATESPACE, "name": template},
        "status": {"state": state, "snapshots": [{"owner": "SNAPSHOT_OWNER_ACTOR" if own_snapshot else "SNAPSHOT_OWNER_TAG"}]},
    }
    if tag:
        actor["sourceTag"] = {"atespace": config.ATESPACE, "name": tag}
    return actor


@pytest.fixture
def world(monkeypatch):
    """A cluster made of dicts. Tests fill in templates, actors, policies, replies, and events."""
    state = {"templates": {}, "actors": {}, "policies": set(), "replies": {}, "events": {}, "tags": {}}
    monkeypatch.setattr(cluster, "run", lambda argv, timeout=30, input=None: subprocess.CompletedProcess(argv, 0, "sha256:x", ""))
    # Version 3 is another image than the later ones, which one check compares.
    monkeypatch.setattr(cluster, "pushed_image", lambda tag, registry: IMAGE if tag != "v3" else IMAGE_V3)
    monkeypatch.setattr(cluster, "list_workers", lambda: [{"labels": {"workload": "chat-agent"}, "status": {"state": "WORKER_STATE_ACTIVE"}}])
    monkeypatch.setattr(cluster, "get_template", lambda name, atespace=config.ATESPACE: state["templates"].get(name))
    monkeypatch.setattr(cluster, "get_actor", lambda name, atespace=config.ATESPACE: state["actors"].get(name))
    monkeypatch.setattr(cluster, "list_actors", lambda atespace=config.ATESPACE: list(state["actors"].values()))
    monkeypatch.setattr(cluster, "get_tag", lambda name, atespace=config.ATESPACE: state["tags"].get(name))
    # Events are kept by the actor's unique id: an actor made again under an old name starts with none.
    monkeypatch.setattr(cluster, "actor_events", lambda name, atespace=config.ATESPACE, since="1h", uid="": state["events"].get(uid, []))
    policy = {"rules": [{"https": {"hostnames": [_host()]}}]}
    monkeypatch.setattr(cluster, "get_egress_policy", lambda name, atespace=config.ATESPACE: policy if name in state["policies"] else None)
    # Each module of checks holds its own name for the function that asks a running actor something.
    for module in (common, state_that_lasts, save_points_and_copies):
        monkeypatch.setattr(module, "actor_request", lambda name, path: state["replies"].get((name, path), (0, "no proxy")))
    return state


def _failed(results):
    return [r.label for r in results if not r.ok]


# State that lasts ------------------------------------------------------------


def test_a_volume_wants_the_volume_the_policy_and_a_suspend(world):
    checks.names()
    assert "kubectl ate create actor-template" in checks.run("a_volume", config.Settings())[-1].detail
    world["templates"][config.TEMPLATE_V3] = _template(config.TEMPLATE_V3, image=IMAGE_V3)
    world["actors"]["dave"] = _actor("dave", config.TEMPLATE_V3, own_snapshot=False)
    world["replies"][("dave", "/notes")] = (200, {"notes": []})
    assert _failed(checks.run("a_volume", config.Settings())) == [
        f"dave has an egress policy that allows {_host()}",
        "dave has been suspended at least once",
        "dave has at least one note on his volume",
    ]
    world["policies"].add("dave")
    world["actors"]["dave"] = _actor("dave", config.TEMPLATE_V4)  # he moves on two steps later
    world["replies"][("dave", "/notes")] = (200, {"notes": ["My dog is called Rex."]})
    assert checks.run("a_volume", config.Settings()).passed
    # A template without the volume, or with it somewhere else, is explained.
    world["templates"][config.TEMPLATE_V3]["volumes"] = []
    assert f"The template has a durableDir volume mounted at {config.DATA_MOUNT}" in _failed(checks.run("a_volume", config.Settings()))


def test_a_new_version_wants_dave_moved_with_his_note(world):
    checks.names()
    world["templates"][config.TEMPLATE_V4] = _template(config.TEMPLATE_V4)
    world["actors"]["dave"] = _actor("dave", config.TEMPLATE_V3)
    results = checks.run("a_new_version", config.Settings())
    assert not results.passed and "kubectl ate update actor dave --template" in results[-1].detail
    world["actors"]["dave"] = _actor("dave", config.TEMPLATE_V4)
    world["replies"][("dave", "/state")] = (200, {"notes": 1, "messages": 0, "answered_since_start": 0})
    assert _failed(checks.run("a_new_version", config.Settings())) == ["dave has talked since the move, so there is a conversation on his volume"]
    world["replies"][("dave", "/state")] = (200, {"notes": 1, "messages": 2, "answered_since_start": 1})
    assert checks.run("a_new_version", config.Settings()).passed
    # The file comes asking for a memory snapshot. A template that asks for less is caught here, not a step later.
    world["templates"][config.TEMPLATE_V4] = _template(config.TEMPLATE_V4, fidelity="SNAPSHOT_FIDELITY_VOLUMES")
    results = checks.run("a_new_version", config.Settings())
    assert _failed(results) == [f"Template {config.TEMPLATE_V4} saves memory, as template-v4.yaml came"]
    assert "put the line back" in next(r for r in results if not r.ok).detail


def test_snapshot_kinds_wants_a_cold_boot_with_the_conversation_kept(world):
    checks.names()
    lean = config.TEMPLATE_V4_LEAN
    world["templates"][lean] = _template(lean, fidelity="SNAPSHOT_FIDELITY_VOLUMES")
    world["actors"]["erin"] = _actor("erin", lean)
    world["policies"].add("erin")
    # She has answered every message in one run: no suspend in between.
    world["replies"][("erin", "/state")] = (200, {"notes": 1, "messages": 4, "answered_since_start": 2})
    assert _failed(checks.run("snapshot_kinds", config.Settings())) == ["erin woke with her conversation, in a program that started from the beginning"]
    world["replies"][("erin", "/state")] = (200, {"notes": 1, "messages": 6, "answered_since_start": 1})
    assert checks.run("snapshot_kinds", config.Settings()).passed
    world["templates"][lean]["snapshotConfig"]["preferredFidelity"] = "SNAPSHOT_FIDELITY_MEMORY"
    assert f"Template {lean} asks for SNAPSHOT_FIDELITY_VOLUMES" in _failed(checks.run("snapshot_kinds", config.Settings()))


# Save points and copies --------------------------------------------------------


def test_an_earlier_local_step_still_passes_with_a_later_version_of_the_agent(world):
    # The version 5 agent adds its name to /state. The step that introduced /state must not mind.
    course = lessons.load_course()
    chapter, step = course.step(f"{SAVE}/01-know-your-name")
    workspace.write("agent.py", lessons.learner_file(chapter, step.index, "agent.py", "solution", config.lesson_variables(config.Settings())))
    for name in ("notes_in_a_file", "keep_the_conversation"):
        results = checks.run(name, config.Settings())
        assert results.passed, (name, [(r.label, r.detail) for r in results if not r.ok])


def test_know_your_name_tries_the_agent_then_looks_at_the_cluster(world):
    course = lessons.load_course()
    chapter, step = course.step(f"{SAVE}/01-know-your-name")
    values = config.lesson_variables(config.Settings())
    workspace.write("agent.py", lessons.learner_file(chapter, step.index, "agent.py", "start", values))
    results = checks.run(step.check, config.Settings())
    assert _failed(results) == ["GET /state names the actor from the file that ACTOR_NAME_FILE points at"]
    workspace.write("agent.py", lessons.learner_file(chapter, step.index, "agent.py", "solution", values))
    v5 = config.TEMPLATE_V5
    world["templates"][v5] = _template(v5, name_file=True)
    world["actors"]["frank"] = _actor("frank", v5)
    world["policies"].add("frank")
    world["replies"][("frank", "/state")] = (200, {"actor": "frank", "notes": 0, "messages": 0, "answered_since_start": 0})
    assert checks.run(step.check, config.Settings()).passed
    # A template that does not write the name file is told so.
    world["templates"][v5] = _template(v5)
    assert f"The template writes the actor's name to {config.ACTOR_INFO_DIR}/{config.ACTOR_NAME_FILE}" in _failed(checks.run(step.check, config.Settings()))


def test_tag_and_copy(world):
    checks.names()
    v5, tag = config.TEMPLATE_V5, config.TAG_NAME
    assert "kubectl ate create tag" in checks.run("tag_a_conversation", config.Settings())[0].detail
    world["templates"][v5] = _template(v5, name_file=True)
    snapshot = {"durableSnapshot": {"state": "SNAPSHOT_STORAGE_STATE_COMPLETED"}, "fidelity": "SNAPSHOT_FIDELITY_MEMORY"}
    world["tags"][tag] = {"sourceActor": {"name": "frank"}, "status": {"actorTemplateUid": f"uid-of-{v5}", "snapshot": snapshot}}
    assert checks.run("tag_a_conversation", config.Settings()).passed
    world["tags"][tag]["sourceActor"]["name"] = "dave"
    assert _failed(checks.run("tag_a_conversation", config.Settings())) == ["The tag was taken from frank"]
    world["tags"][tag]["sourceActor"]["name"] = "frank"
    # Without the template, or without a record of the template on the tag, nothing is taken for granted.
    template = world["templates"].pop(v5)
    del world["tags"][tag]["status"]["actorTemplateUid"]
    assert _failed(checks.run("tag_a_conversation", config.Settings())) == [f"The snapshot was taken under template {v5}"]
    world["templates"][v5] = template
    world["tags"][tag]["status"]["actorTemplateUid"] = f"uid-of-{v5}"
    # A copy must come from the tag, know its own name, and have been spoken to.
    world["actors"]["grace"] = _actor("grace", v5)
    assert "started from the template alone" in checks.run("start_from_a_tag", config.Settings())[-1].detail
    world["actors"]["grace"] = _actor("grace", v5, tag=tag)
    world["policies"].add("grace")
    world["replies"][("grace", "/state")] = (200, {"actor": "frank", "notes": 1, "messages": 2, "answered_since_start": 1})
    assert _failed(checks.run("start_from_a_tag", config.Settings())) == [
        'grace says her name is "grace", not "frank"',
        "grace has a conversation of her own on top of frank's",
    ]
    world["replies"][("grace", "/state")] = (200, {"actor": "grace", "notes": 1, "messages": 4, "answered_since_start": 2})
    assert checks.run("start_from_a_tag", config.Settings()).passed


def test_revert_and_crash_are_read_from_the_control_planes_record(world):
    checks.names()
    v5 = config.TEMPLATE_V5
    world["actors"]["grace"] = _actor("grace", v5)
    world["replies"][("grace", "/notes")] = (200, {"notes": ["briefing", "Always answer like a pirate."]})
    world["replies"][("grace", "/state")] = (200, {"actor": "grace", "notes": 2, "messages": 6, "answered_since_start": 3})
    assert _failed(checks.run("revert_a_bad_turn", config.Settings())) == [
        "grace was reverted within the last hour",
        "grace has her notes, without the pirate note",
    ]
    world["events"]["uid-of-grace"] = [{"time": "1", "operation": "revert", "state": "suspended"}]
    world["replies"][("grace", "/notes")] = (200, {"notes": ["briefing"]})
    assert checks.run("revert_a_bad_turn", config.Settings()).passed
    # A grace who was deleted and made again has not been reverted, whatever happened to the first one.
    world["actors"]["grace"] = _actor("grace", v5, uid="second-grace")
    assert _failed(checks.run("revert_a_bad_turn", config.Settings())) == ["grace was reverted within the last hour"]
    world["actors"]["grace"] = _actor("grace", v5)
    # A crash: recorded for grace, and nobody may be left crashed.
    world["actors"]["frank"] = _actor("frank", v5, state="ACTOR_STATE_CRASHED")
    assert _failed(checks.run("crash_and_recover", config.Settings())) == ["grace crashed within the last hour", "No actor is left crashed"]
    world["events"]["uid-of-grace"].append({"time": "2", "operation": "unknown", "state": "crashed"})
    world["actors"]["frank"] = _actor("frank", v5, state=SUSPENDED)
    assert checks.run("crash_and_recover", config.Settings()).passed


def test_actor_events_come_from_the_control_planes_log(monkeypatch):
    def line(name, operation, state, time_, msg="Actor state changed", atespace=config.ATESPACE, uid="first"):
        record = {"time": time_, "msg": msg, "ate.atespace": atespace, "ate.actor.name": name, "ate.actor.uid": uid}
        return json.dumps({**record, "ate.actor.operation.name": operation, "ate.actor.state": state}, separators=(",", ":"))

    log = "\n".join(
        [
            line("grace", "resume", "running", "2026-01-01T00:00:03Z"),
            "not json at all",
            line("grace", "revert", "suspended", "2026-01-01T00:00:02Z"),
            line("frank", "suspend", "suspended", "2026-01-01T00:00:01Z"),
            line("grace", "unknown", "crashed", "2026-01-01T00:00:04Z", msg="Actor crashed"),
            line("grace", "resume", "running", "2026-01-01T00:00:05Z", atespace="another"),
            line("grace", "resume", "running", "2026-01-01T00:00:06Z", msg="Something else"),
        ]
    )
    seen = []
    monkeypatch.setattr(cluster, "kubectl", lambda *args, timeout=30: seen.append(args) or subprocess.CompletedProcess(args, 0, log, ""))
    events = cluster.actor_events("grace")
    # Oldest first, whichever replica logged them, and only this actor in this atespace.
    assert [(e["operation"], e["state"]) for e in events] == [("revert", "suspended"), ("resume", "running"), ("unknown", "crashed")]
    assert "--tail=-1" in seen[0] and "--since=1h" in seen[0] and "app=ate-api-server" in seen[0]
    # With a uid, an earlier actor of the same name does not count.
    assert len(cluster.actor_events("grace", uid="first")) == 3 and cluster.actor_events("grace", uid="second") == []
    monkeypatch.setattr(cluster, "kubectl", lambda *args, timeout=30: subprocess.CompletedProcess(args, 1, "", "no cluster"))
    assert cluster.actor_events("grace") == []


# A front door for many users -----------------------------------------------------


def _door(kind, step_id="04-leave-nothing-behind"):
    course = lessons.load_course()
    chapter, step = course.step(f"{DOOR}/{step_id}")
    workspace.write("frontdoor.py", lessons.learner_file(chapter, step.index, "frontdoor.py", kind, config.lesson_variables(config.Settings())))
    return step


def test_the_console_runs_the_front_door_and_no_other_program():
    command = runner.parse("python3 frontdoor.py")
    assert command.background and command.port == config.FRONT_DOOR_PORT and command.env == {"PORT": str(config.FRONT_DOOR_PORT)}
    with pytest.raises(runner.CommandError, match="python3 agent.py and python3 frontdoor.py"):
        runner.parse("python3 other.py")
    assert config.FRONT_DOOR_PORT not in config.PROXY_PORTS and config.FIRST_ACTOR_PORT not in config.PROXY_PORTS


def test_the_finished_door_serves_wakes_suspends_and_deletes():
    _door("solution")
    known = {f"{config.USER_PREFIX}old": RUNNING, "frank": RUNNING}
    with FrontDoor(actors=known, idle_seconds=1.0) as door:
        # It learned of the user who already had an actor, and ignores actors that are not users'.
        assert [u["user"] for u in door.request("GET", "/users")[1]["users"]] == ["old"]
        assert door.request("POST", "/chat/zoe", {"message": "hi"}) == (200, {"reply": f"a reply from {config.USER_PREFIX}zoe"})
        assert ["create", "actor", f"{config.USER_PREFIX}zoe", "--template", config.TEMPLATE_V5, "--tag", config.TAG_NAME] in door.calls
        time.sleep(2.0)
        assert door.actors == {f"{config.USER_PREFIX}old": SUSPENDED, "frank": RUNNING, f"{config.USER_PREFIX}zoe": SUSPENDED}
        assert door.request("POST", "/chat/zoe", {"message": "hi"})[0] == 200 and door.actors[f"{config.USER_PREFIX}zoe"] == RUNNING
        assert door.request("POST", "/chat/not-a-name!", {"message": "hi"})[0] == 404
        assert door.stop() and door.calls[-1] == ["suspend", "actor", f"{config.USER_PREFIX}zoe", "--mode=sync"]


@pytest.mark.parametrize(
    "step_id, check, first_failure",
    [
        ("01-one-program-in-front", "one_program_in_front", "A new user's first message is answered by an actor of their own"),
        ("03-suspend-the-idle", "suspend_the_idle", "The door suspends an actor whose user has been quiet for IDLE_SECONDS"),
        ("04-leave-nothing-behind", "leave_nothing_behind", "When the door stops, it suspends the actors it woke, with --mode=sync"),
    ],
)
def test_each_door_step_fails_before_its_function_is_written_and_passes_after(world, step_id, check, first_failure):
    tag = config.TAG_NAME
    for name in ("ada", "ben", "cleo"):
        world["actors"][config.USER_PREFIX + name] = _actor(config.USER_PREFIX + name, config.TEMPLATE_V5, state=SUSPENDED, tag=tag)
        world["policies"].add(config.USER_PREFIX + name)
    _door("start", step_id)
    assert _failed(checks.run(check, config.Settings())) == [first_failure]
    _door("solution", step_id)
    results = checks.run(check, config.Settings())
    assert results.passed, [(r.label, r.detail) for r in results if not r.ok]


def _write_door(change):
    """The finished door with one thing done wrong."""
    _door("solution")
    source = workspace.read("frontdoor.py")
    old, new = change
    assert source.count(old) == 1, old
    workspace.write("frontdoor.py", source.replace(old, new))


def test_a_door_that_ignores_what_substrate_answers_is_caught(world):
    for name in ("ada", "ben", "cleo"):
        world["actors"][config.USER_PREFIX + name] = _actor(config.USER_PREFIX + name, config.TEMPLATE_V5, state=SUSPENDED, tag=config.TAG_NAME)
        world["policies"].add(config.USER_PREFIX + name)
    wrong = {
        # Creates without asking first.
        "A user who already has an actor is answered without a new one being made": (
            '    exists, _ = ate("get", "actor", actor)\n    if exists:\n        return True\n',
            "",
        ),
        "When the actor cannot be created, the door says so, and gives it no policy": ("    if not created:\n        return False\n", ""),
        "When the policy cannot be created, the door says so, and deletes the actor again": (
            '        ate("delete", "actor", actor)\n        return False\n',
            "        pass\n",
        ),
    }
    for label, change in wrong.items():
        _write_door(change)
        assert label in _failed(checks.run("one_program_in_front", config.Settings())), label
    # Forgetting a user whose actor is still there.
    _write_door(("    if not deleted:\n        return False\n", ""))
    assert _failed(checks.run("leave_nothing_behind", config.Settings())) == ["A user whose actor could not be deleted is not forgotten"]


def test_the_stand_in_is_the_only_kubectl_the_door_can_find(monkeypatch, tmp_path):
    # A real kubectl on the path must never be reached, even when the stand-in could not start.
    real = tmp_path / "bin"
    real.mkdir()
    (real / "kubectl").write_text("#!/bin/sh\ntouch " + str(tmp_path / "real-kubectl-ran") + "\n")
    (real / "kubectl").chmod(0o755)
    monkeypatch.setenv("PATH", f"{real}:/usr/bin:/bin")
    _door("solution")
    with FrontDoor() as door:
        assert door.request("POST", "/chat/zoe", {"message": "hi"})[0] == 200
    assert not (tmp_path / "real-kubectl-ran").exists()


def test_the_door_checks_look_at_the_cluster_too(world):
    _door("solution")
    assert _failed(checks.run("one_program_in_front", config.Settings())) == [
        f"On your cluster, the door has made an actor for a user, from the tag {config.TAG_NAME} and with a policy"
    ]
    assert _failed(checks.run("an_actor_per_user", config.Settings()))[0] == "At least three users have an actor on your cluster"
    # An actor made by hand, without the tag, does not count.
    for name in ("ada", "ben", "cleo"):
        world["actors"][config.USER_PREFIX + name] = _actor(config.USER_PREFIX + name, config.TEMPLATE_V5, tag="" if name == "cleo" else config.TAG_NAME)
        world["policies"].add(config.USER_PREFIX + name)
    results = checks.run("an_actor_per_user", config.Settings())
    assert _failed(results) == [f"Every one of them started from the tag {config.TAG_NAME} and has its own egress policy"]
    assert f"{config.USER_PREFIX}cleo" in results[-1].detail
