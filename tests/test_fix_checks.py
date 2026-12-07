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


"""How a check runs the learner's programs, and what the tutor is shown of the cluster.

A check must not hand the learner's program a credential, must not touch the
files the learner's own runs left behind, must leave no process running, and
must not pass a program that only looks right.
"""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tutor import checks, cluster, config, evidence, lessons, localapp, workspace
from tutor.localapp import ActorProxy, FrontDoor, LocalAgent, LocalAgentError

RUNNING = "ACTOR_STATE_RUNNING"
SUSPENDED = "ACTOR_STATE_SUSPENDED"
CREDENTIALS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "VERTEX_ACCESS_TOKEN", "TUTOR_API_KEY")
# An agent that says which credentials it was given, and where it keeps its files.
TELLTALE = (
    "import json, os\n"
    "from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer\n"
    "data = os.environ.get('DATA_DIR', 'data')\n"
    "os.makedirs(data, exist_ok=True)\n"
    "open(os.path.join(data, 'history.json'), 'w').write('[\"written by the check\"]')\n"
    f"print('I hold: ' + ' '.join(os.environ.get(name, '-') for name in {CREDENTIALS!r}), flush=True)\n"
    "class H(BaseHTTPRequestHandler):\n"
    "    def do_GET(self):\n"
    "        body = json.dumps({'data': data}).encode()\n"
    "        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)\n"
    "    def log_message(self, *a): pass\n"
    "ThreadingHTTPServer((os.environ['HOST'], int(os.environ['PORT'])), H).serve_forever()\n"
)


def _solution(key: str, name: str) -> str:
    chapter, step = lessons.load_course().step(key)
    return lessons.learner_file(chapter, step.index, name, "solution", config.lesson_variables(config.Settings()))


def _failed(results):
    return [r.label for r in results if not r.ok]


# The learner's agent, run by a check ---------------------------------------------


def test_the_agent_gets_no_credential_and_a_data_folder_of_its_own(monkeypatch):
    for name in CREDENTIALS:
        monkeypatch.setenv(name, f"secret-of-{name}")
    kept = config.WORKSPACE_DIR / "data" / "history.json"
    kept.parent.mkdir(parents=True)
    kept.write_text('["the learner\'s own conversation"]')
    workspace.write("agent.py", TELLTALE)
    with LocalAgent() as agent:
        status, body = agent.request("GET", "/")
        assert status == 200
        assert "I hold: - - - -" in agent.output()
        # Its files went to a folder that is not the learner's, and that is gone afterwards.
        folder = body["data"]
        assert os.path.isfile(os.path.join(folder, "history.json")) and not folder.startswith(str(config.WORKSPACE_DIR))
    assert not os.path.exists(folder)
    assert kept.read_text() == '["the learner\'s own conversation"]'
    # A check that names a folder gets that one, and a credential it passes on purpose arrives.
    with LocalAgent(env={"DATA_DIR": str(config.STATE_DIR / "chosen"), "GEMINI_API_KEY": "given-on-purpose"}) as agent:
        assert agent.request("GET", "/")[1]["data"] == str(config.STATE_DIR / "chosen")
        assert "I hold: given-on-purpose - - -" in agent.output()


def test_what_a_program_printed_is_shown_without_the_learners_credential():
    config.save_gemini_api_key("a-real-looking-key-0123456789")
    printer = "import sys\nprint('my key is a-real-looking-key-0123456789', flush=True)\nsys.exit(1)\n"
    workspace.write("agent.py", printer)
    with pytest.raises(LocalAgentError) as agent_error:
        with LocalAgent():
            pass
    assert "my key is <redacted>" in str(agent_error.value)
    workspace.write("frontdoor.py", printer)
    with pytest.raises(LocalAgentError) as door_error:
        with FrontDoor():
            pass
    assert "my key is <redacted>" in str(door_error.value)


def test_a_check_result_never_carries_the_learners_credential(monkeypatch):
    config.save_gemini_api_key("a-real-looking-key-0123456789")

    def quotes_the_key(settings):
        results = checks.Results()
        results.fail("The reply is right", "Got: a-real-looking-key-0123456789")
        return results

    def breaks(settings):
        raise RuntimeError("could not read a-real-looking-key-0123456789")

    checks.names()
    monkeypatch.setitem(checks._registry, "quotes_the_key", quotes_the_key)
    monkeypatch.setitem(checks._registry, "breaks", breaks)
    assert checks.run("quotes_the_key", config.Settings())[0].detail == "Got: <redacted>"
    broken = checks.run("breaks", config.Settings())[0]
    assert "a-real-looking-key" not in broken.detail and "<redacted>" in broken.detail


@pytest.mark.parametrize("check", ["write_the_agent", "give_it_a_memory", "ready_endpoint"])
def test_the_first_chapters_checks_do_not_touch_what_a_later_agent_saved(check):
    """The agent of a later chapter keeps its conversation in a file, and calls the model on every message."""
    workspace.write("agent.py", _solution("save-points-and-copies/01-know-your-name", "agent.py"))
    kept = config.WORKSPACE_DIR / "data" / "history.json"
    kept.parent.mkdir(parents=True)
    original = json.dumps([{"role": "user", "text": "kept"}, {"role": "agent", "text": "kept too"}])
    kept.write_text(original)
    results = checks.run(check, config.Settings())
    assert results.passed, [(r.label, r.detail) for r in results if not r.ok]
    assert kept.read_text() == original


def test_a_start_that_fails_early_leaves_nothing_open():
    workspace.write("frontdoor.py", "print('never run')\n")
    (config.WORKSPACE_DIR / "agent.py").symlink_to(config.WORKSPACE_DIR / "frontdoor.py")
    agent = LocalAgent()
    with pytest.raises(workspace.WorkspaceError):
        agent.__enter__()
    assert agent._log.closed and not os.path.exists(agent._data.name)
    (config.WORKSPACE_DIR / "agent.py").unlink()
    (config.WORKSPACE_DIR / "frontdoor.py").unlink()
    (config.WORKSPACE_DIR / "frontdoor.py").symlink_to(config.WORKSPACE_DIR / "elsewhere.py")
    door = FrontDoor()
    with pytest.raises(workspace.WorkspaceError):
        door.__enter__()
    assert door._log.closed and not os.path.exists(door._home.name)


def test_a_request_to_this_machine_ignores_the_shells_web_proxy(monkeypatch):
    class Hello(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"hi")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Hello)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # Nothing listens on port 9. A request sent through this proxy fails.
        for name in ("HTTP_PROXY", "http_proxy"):
            monkeypatch.setenv(name, "http://127.0.0.1:9")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        # Python reads the proxy settings once, when it first opens a URL. Make it read them again,
        # as a runner would that was started from a shell with these variables set.
        monkeypatch.setattr(urllib.request, "_opener", None)
        assert localapp.http_request(f"http://127.0.0.1:{server.server_address[1]}/") == (200, "hi")
    finally:
        server.shutdown()
        server.server_close()


def test_a_proxy_that_ignores_the_first_signal_is_still_gone_afterwards():
    proxy = ActorProxy("alice")
    stubborn = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint('ready', flush=True)\ntime.sleep(60)\n"
    proxy._process = subprocess.Popen([sys.executable, "-u", "-c", stubborn], stdout=subprocess.PIPE)
    proxy._process.stdout.readline()
    proxy.__exit__()
    proxy._process.stdout.close()
    # Killed, and waited for: no process is left, not even a finished one that nobody collected.
    assert proxy._process.returncode == -signal.SIGKILL


# The front door, run by a check --------------------------------------------------


def _door(change=None, step="04-leave-nothing-behind"):
    """Writes the lesson's finished door, optionally with one thing done wrong."""
    source = _solution(f"a-front-door/{step}", "frontdoor.py")
    if change:
        old, new = change
        assert source.count(old) == 1, old
        source = source.replace(old, new)
    workspace.write("frontdoor.py", source)


def test_the_door_never_gives_a_port_out_twice():
    """A proxy that was just stopped may still hold its port when the next user arrives."""
    _door()
    with FrontDoor() as door:
        assert door.request("POST", "/chat/zoe", {"message": "hi"})[0] == 200
        assert door.request("DELETE", "/users/zoe")[0] == 200
        assert door.request("POST", "/chat/yan", {"message": "hi"})[0] == 200
        first, second = door.proxy_ports(f"{config.USER_PREFIX}zoe"), door.proxy_ports(f"{config.USER_PREFIX}yan")
        assert len(first) == 1 and len(second) == 1 and first != second


def test_the_harness_sees_a_proxy_the_door_left_running():
    # stop_proxies() is part of what the lesson gives. Without it the proxies outlive the door.
    _door(('        if entry["proxy"]:\n            entry["proxy"].terminate()\n', "        pass\n"))
    with FrontDoor() as door:
        assert door.request("POST", "/chat/zoe", {"message": "hi"})[0] == 200
        assert door.open_proxies() == [f"{config.USER_PREFIX}zoe"]
        assert door.stop() is True
        assert door.left_open == [f"{config.USER_PREFIX}zoe"]
        # The harness stopped it then: nothing a check started survives the check.
        assert door.open_proxies() == []
    _door()
    with FrontDoor() as door:
        door.request("POST", "/chat/zoe", {"message": "hi"})
        assert door.stop() is True and door.left_open == []


@pytest.mark.parametrize(
    "change, label",
    [
        # forget() leaves the deleted user's proxy running.
        (
            ('    if entry["proxy"]:\n        entry["proxy"].terminate()\n    with lock:', "    with lock:"),
            "It also stops the proxy that led to that actor",
        ),
        # forget() stops a proxy without asking whether there is one.
        (
            ('    if entry["proxy"]:\n        entry["proxy"].terminate()\n    with lock:', '    entry["proxy"].terminate()\n    with lock:'),
            "DELETE also works for a user the door has not talked to since it started",
        ),
        # close() marks an actor as put away without putting it away.
        (
            ('            ate("suspend", "actor", entry["actor"], "--mode=sync")\n', ""),
            "When the door stops, it suspends the actors it woke, with --mode=sync",
        ),
    ],
)
def test_leave_nothing_behind_catches_a_forget_or_a_close_that_only_looks_right(change, label):
    _door(change)
    assert _failed(checks.run("leave_nothing_behind", config.Settings())) == [label]


def test_leave_nothing_behind_shows_what_the_door_printed_when_a_delete_crashes():
    _door(('    if entry["proxy"]:\n        entry["proxy"].terminate()\n    with lock:', '    entry["proxy"].terminate()\n    with lock:'))
    results = checks.run("leave_nothing_behind", config.Settings())
    detail = next(r.detail for r in results if not r.ok)
    assert "'NoneType' object has no attribute 'terminate'" in detail and "is None" in detail


def test_suspend_the_idle_wants_a_failed_suspend_tried_again(monkeypatch):
    actor = {"metadata": {"name": f"{config.USER_PREFIX}ada"}, "status": {"state": SUSPENDED, "snapshots": [{"owner": "SNAPSHOT_OWNER_ACTOR"}]}}
    monkeypatch.setattr(cluster, "list_actors", lambda: [actor])
    _door(step="03-suspend-the-idle")
    results = checks.run("suspend_the_idle", config.Settings())
    assert results.passed, [(r.label, r.detail) for r in results if not r.ok]
    # The stand-in for kubectl refuses the suspend, as Substrate does for an actor it cannot save right now.
    with FrontDoor(actors={f"{config.USER_PREFIX}refusedsuspend": RUNNING}, idle_seconds=0.2) as door:
        time.sleep(1.5)
        assert len([call for call in door.calls if call[:2] == ["suspend", "actor"]]) >= 2
        assert door.actors == {f"{config.USER_PREFIX}refusedsuspend": RUNNING}


# What the tutor is shown of the cluster ------------------------------------------


@pytest.fixture
def cluster_views(monkeypatch):
    """A cluster that answers every command with the command itself, and remembers what was asked."""
    asked = []

    def ate(*args, **kwargs):
        asked.append(("ate", *args))
        return subprocess.CompletedProcess(args, 0, " ".join(args) + "\n", "")

    def kubectl(*args, **kwargs):
        asked.append(("kubectl", *args))
        return subprocess.CompletedProcess(args, 0, " ".join(args) + "\n", "")

    state = {"actors": [], "errors": {}, "asked": asked}
    monkeypatch.setattr(cluster, "ate", ate)
    monkeypatch.setattr(cluster, "kubectl", kubectl)
    monkeypatch.setattr(cluster, "list_actors", lambda: state["actors"])
    monkeypatch.setattr(
        cluster,
        "get_template",
        lambda name: {"status": {"goldenSnapshotStatus": {"errorMessage": state["errors"][name]}}} if name in state["errors"] else {},
    )
    monkeypatch.setattr(cluster, "actor_logs", lambda name: "\n".join(f"{name} line {n}" for n in range(60)))
    return state


def _actor(name, state=RUNNING):
    return {"metadata": {"name": name}, "status": {"state": state}}


def _step(key):
    return lessons.load_course().step(key)[1]


def test_every_chapter_says_what_the_tutor_should_be_shown():
    course = lessons.load_course()
    assert set(evidence.CHAPTERS) == {chapter.id for chapter in course.chapters}
    # Every actor and template the lessons name by a variable is one the tutor can be shown.
    names = {name for uses in evidence.CHAPTERS.values() for name in uses.templates}
    assert names == {config.TEMPLATE_V1, config.TEMPLATE_V2, config.TEMPLATE_V3, config.TEMPLATE_V4, config.TEMPLATE_V4_LEAN, config.TEMPLATE_V5}


def test_the_first_chapter_is_shown_only_its_own_things(cluster_views):
    cluster_views["actors"] = [_actor("alice"), _actor("bob", SUSPENDED), _actor("dave"), _actor(f"{config.USER_PREFIX}ada")]
    cluster_views["errors"] = {config.TEMPLATE_V1: "probe failed", config.TEMPLATE_V3: "not this chapter's"}
    views = evidence.collect(_step("your-first-actor/08-first-actor"))
    assert views[f"golden snapshot error of template {config.TEMPLATE_V1}"] == "probe failed"
    assert list(key for key in views if key.startswith("last log lines")) == ["last log lines of actor alice"]
    # The last lines only: the prompt has to stay short.
    assert views["last log lines of actor alice"].splitlines() == [f"alice line {n}" for n in range(35, 60)]
    assert not any("policy" in key or "tags" in key or config.TEMPLATE_V3 in key for key in views)


def test_a_later_chapter_is_shown_its_own_actors_first_and_the_earlier_ones_after(cluster_views):
    cluster_views["actors"] = [_actor("alice"), _actor("carol"), _actor("frank"), _actor("grace", SUSPENDED), _actor("dave")]
    cluster_views["errors"] = {config.TEMPLATE_V5: "image not found", config.TEMPLATE_V2: "old"}
    views = evidence.collect(_step("save-points-and-copies/03-start-from-a-tag"))
    keys = list(views)
    assert f"kubectl ate get tags -a {config.ATESPACE}" in keys
    assert f"golden snapshot error of template {config.TEMPLATE_V5}" in keys and f"golden snapshot error of template {config.TEMPLATE_V2}" in keys
    # Logs for at most three running actors, this chapter's first, then the chapter before it.
    assert [key for key in keys if key.startswith("last log lines")] == [
        "last log lines of actor frank",
        "last log lines of actor dave",
        "last log lines of actor carol",
    ]
    # The policy of each of this chapter's actors, running or not. A copy made from a tag starts without one.
    assert [key for key in keys if key.startswith("egress policy")] == ["egress policy of actor frank", "egress policy of actor grace"]
    assert views["egress policy of actor grace"] == f"get egress-policy grace -a {config.ATESPACE} -o yaml"


def test_the_front_door_chapter_is_shown_the_users_actors(cluster_views):
    users = [f"{config.USER_PREFIX}{name}" for name in ("ada", "ben", "cleo", "dora")]
    cluster_views["actors"] = [_actor("frank"), *[_actor(name) for name in users]]
    views = evidence.collect(_step("a-front-door/02-an-actor-per-user"))
    assert [key for key in views if key.startswith("egress policy")] == [f"egress policy of actor {name}" for name in users[:3]]
    assert [key for key in views if key.startswith("last log lines")] == [f"last log lines of actor {name}" for name in users[:3]]
    # Nothing that changes the cluster was run.
    assert all(call[1] in ("get", "logs") for call in cluster_views["asked"])


def test_a_cluster_that_does_not_answer_is_asked_once(cluster_views, monkeypatch):
    asked = []

    def unreachable(*args, **kwargs):
        asked.append(args)
        return subprocess.CompletedProcess(args, 1, "", "Unable to connect to the server")

    monkeypatch.setattr(cluster, "ate", unreachable)
    assert evidence.collect(_step("state-that-lasts/02-a-volume")) == {"kubectl ate get workers": "Unable to connect to the server"}
    assert len(asked) == 1
    # A step that runs on this machine alone asks the cluster nothing.
    assert evidence.collect(_step("state-that-lasts/01-notes-in-a-file")) == {} and len(asked) == 1


# Lesson variables, and the walk ---------------------------------------------------


def test_a_variable_that_only_a_condition_names_is_found():
    assert lessons.variable_names("{{#if VERTEX}}\nUse {{HOST}}.\n{{/if}} Then {{PORT}}.") == {"VERTEX", "HOST", "PORT"}
    assert lessons.variable_names("docker inspect --format '{{index .RepoDigests 0}}'") == set()


def test_the_walk_knows_which_port_a_proxy_command_opens():
    spec = importlib.util.spec_from_file_location("walk", config.REPO_ROOT / "tests" / "e2e" / "walk.py")
    walk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(walk)
    found = {}
    course = lessons.load_course()
    values = config.lesson_variables(config.Settings())
    # Every proxy command the lessons show names an actor the walk knows the port of.
    for chapter in course.chapters:
        for step in chapter.steps:
            for line in lessons.substitute(step.body, values).splitlines():
                match = walk._PROXY_COMMAND.match(line.strip())
                if match:
                    found[match.group(1)] = int(match.group(2) or walk.PROXY_PORTS[match.group(1)])
    assert found == walk.PROXY_PORTS
    assert not walk._PROXY_COMMAND.match("kubectl ate get actor alice -a tutorial")
    assert walk.listening(1) is False


def test_the_door_reminds_the_learner_of_every_command_its_functions_need():
    """The starter file lists the kubectl ate commands as calls, and the list covers what the finished door runs."""
    import ast

    course = lessons.load_course()
    values = config.lesson_variables(config.Settings())
    chapter, first = course.step("a-front-door/01-one-program-in-front")
    _, last = course.step("a-front-door/04-leave-nothing-behind")
    start = lessons.learner_file(chapter, first.index, "frontdoor.py", "start", values)
    finished = lessons.learner_file(chapter, last.index, "frontdoor.py", "solution", values)
    reminder = start[start.index("# The kubectl ate commands") : start.index("def ate(*args):")]
    one_line = " ".join(reminder.replace("#", " ").split())
    # Every call the learner's four functions make, by its literal words: the verb, the noun, and the flags.
    learner_functions = {"ensure_actor", "suspend_idle", "close", "forget"}
    seen = set()
    for function in ast.walk(ast.parse(finished)):
        if isinstance(function, ast.FunctionDef) and function.name in learner_functions:
            for call in ast.walk(function):
                if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "ate":
                    words = [arg.value for arg in call.args if isinstance(arg, ast.Constant)]
                    seen.add(tuple(words))
                    assert f'ate("{words[0]}", "{words[1]}", NAME' in one_line, f"the reminder lacks {words[:2]}"
                    for flag in words[2:]:
                        assert f'"{flag}"' in one_line, f"the reminder lacks {flag}"
    assert len(seen) == 6, seen
    # The same reminder is in every version of the file, so a learner who looks at a solution finds it too.
    for step in (s for s in chapter.steps if "frontdoor.py" in s.files):
        for kind in ("start", "solution"):
            text = lessons.learner_file(chapter, step.index, "frontdoor.py", kind, values)
            if text is not None:
                assert reminder in text
