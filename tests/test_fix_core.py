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


"""Tests for fixes in the runner's core that the review's own tests do not cover."""

import json
import os
import stat
import threading

import pytest
from fastapi.testclient import TestClient

from tutor import ai, config, environment, modelaccess, runner, workspace
from tutor.app import SESSION_HEADER, create_app

HOST = "127.0.0.1:8765"
TOKEN = "launch-token"
WRITE = "your-first-actor/02-write-the-agent"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("tutor.app.READY_SECONDS", 1.5)
    app = create_app(TOKEN, {HOST})
    with TestClient(app, base_url=f"http://{HOST}") as test_client:
        test_client.headers[SESSION_HEADER] = test_client.post("/api/session", json={"token": TOKEN}).json()["session"]
        yield test_client


def _events(response):
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


@pytest.mark.parametrize(
    "command",
    [
        "kubectl -A get pods",  # the command must come first, so the console can tell what it is
        "kubectl -o yaml edit cm foo",
        "kubectl get pods -is https://elsewhere.example",  # -s hidden behind a switch
        "kubectl exec -ti pod-1 -- sh",
        "kubectl exec pod-1 --stdin --tty -- sh",
        "kubectl --namespace=ate-system edit cm foo",
    ],
)
def test_kubectl_commands_the_console_refuses(command):
    with pytest.raises(runner.CommandError):
        runner.parse(command)


def test_kubectl_commands_the_console_reads_right():
    # A namespace may come first, in any of its forms.
    for command in ("kubectl -n ate-system get pods", "kubectl --namespace ate-system get pods", "kubectl --namespace=ate-system get pods"):
        assert runner.parse(command).background is False
    # Following and watching keep running, unless switched off.
    assert runner.parse("kubectl logs -f pod-1 -n ate-system").background is True
    assert runner.parse("kubectl logs pod-1 --follow=false").background is False
    assert runner.parse("kubectl get pods -w").background is True
    assert runner.parse("kubectl get pods -Aw").background is True
    assert runner.parse("kubectl get pods --tty=false").background is False
    # A value that begins with a dash is not a flag of kubectl's.
    assert runner.parse("kubectl logs pod-1 --tail -1").background is False
    # The proxy says which port it opens, so the console can wait for it.
    proxy = runner.parse("kubectl ate proxy actor alice 8000:80 -a tutorial")
    assert proxy.background and proxy.listens == 8000
    assert runner.parse("kubectl ate get actors -a tutorial").listens == 0


@pytest.mark.parametrize(
    "command, port",
    [
        # The first lesson that opens a proxy names no port. kubectl ate then opens 8000.
        ("kubectl ate proxy actor alice -a tutorial", 8000),
        ("kubectl ate proxy actor alice", 8000),
        ("kubectl ate proxy actor alice --atespace tutorial --address 127.0.0.1", 8000),
        # One number is the port on both sides. The atespace's name is not a port.
        ("kubectl ate proxy actor alice 8080 -a tutorial", 8080),
        ("kubectl ate proxy actor alice -a tutorial 8001:80", 8001),
        ("kubectl ate proxy actor alice 8001:80 8002:9090 -a tutorial", 8001),
        # A port kubectl ate will refuse is not waited for, and asking about it must not fail.
        ("kubectl ate proxy actor alice 99999:80 -a tutorial", 0),
        ("kubectl ate proxy actor alice 0:80 -a tutorial", 0),
        ("kubectl ate proxy actor alice web:80 -a tutorial", 0),
    ],
)
def test_the_port_a_proxy_opens_is_read_as_kubectl_ate_reads_it(command, port):
    assert runner.parse(command).listens == port


def test_asking_about_a_number_that_is_no_port_is_not_an_error():
    assert runner.port_in_use(99999) is False
    assert runner.port_in_use(0) is False
    assert runner.port_in_use(-1) is False


def test_curl_reads_an_empty_value_as_a_value():
    # What follows an empty value is checked like any other argument, and a real one still works.
    assert runner.parse("curl --data= localhost:8000/chat").argv[-2:] == ["--data=", "localhost:8000/chat"]
    assert runner.parse("curl --data={} localhost:8000/chat")
    with pytest.raises(runner.CommandError):
        runner.parse("curl -H x --request= --output=/tmp/x localhost:8000")


def test_ls_and_cat_refuse_other_places_as_a_console_refusal():
    workspace.write("agent.py", "x = 1\n")
    assert runner.parse("cat agent.py")
    with pytest.raises(runner.CommandError):
        runner.parse("cat ../secret")


def test_a_background_command_is_ready_when_its_port_is_open(client):
    """The console answers as soon as the program listens, not after a fixed wait, and waits no longer than it has to."""
    config.Settings(agent_port=config.DEFAULT_LOCAL_AGENT_PORT).save()
    workspace.write(
        "agent.py",
        "import os, socket, time\n"
        "s = socket.create_server(('127.0.0.1', int(os.environ['PORT'])))\n"
        "print('listening', flush=True)\ntime.sleep(60)\n",
    )
    events = _events(client.post("/api/run", json={"command": "python3 agent.py"}))
    assert events[-1]["type"] == "background" and events[-1]["job"]["running"]
    assert "listening" in "".join(e["data"] for e in events if e["type"] == "out")
    for job in client.get("/api/jobs").json()["jobs"]:
        client.delete(f"/api/jobs/{job['id']}")


def test_explain_refuses_a_link_made_for_another_run_of_the_same_command(client, monkeypatch):
    class Tutor:
        async def generate(self, system, messages):
            return "It lists your files."

    monkeypatch.setattr(ai, "provider_for", lambda settings: Tutor())
    workspace.write("agent.py", "x = 1\n")
    job = next(e["job"] for e in _events(client.post("/api/run", json={"command": "ls"})) if e["type"] == "start")
    ask = {"step": WRITE, "job": job["id"], "command": "ls"}
    assert client.post("/api/tutor/explain", json={**ask, "started": job["started"]}).status_code == 200
    # A link from before a restart: the same number and the same command, started at another time.
    refused = client.post("/api/tutor/explain", json={**ask, "started": job["started"] - 3600})
    assert refused.status_code == 404 and "Run it again" in refused.json()["detail"]
    # An older page sends no start time. The command still has to match.
    assert client.post("/api/tutor/explain", json=ask).status_code == 200
    assert client.post("/api/tutor/explain", json={**ask, "command": "cat agent.py"}).status_code == 404


def test_what_the_tutor_answers_is_redacted_too(client, monkeypatch):
    secret = "a-key-the-model-repeated-12345"
    config.save_gemini_api_key(secret)

    class Tutor:
        async def generate(self, system, messages):
            return f"Your key is {secret}."

    monkeypatch.setattr(ai, "provider_for", lambda settings: Tutor())
    answer = client.post("/api/tutor/ask", json={"step": WRITE, "question": "What is my key?"}).json()
    assert secret not in answer["html"] and "redacted" in answer["html"]
    assert secret not in (config.STATE_DIR / "tutor-memory.json").read_text()


def test_state_files_are_replaced_in_one_step_and_stay_private():
    config.save_gemini_api_key("first-key-123456")
    config.save_gemini_api_key("second-key-123456")
    assert config.GEMINI_KEY_FILE.read_text() == "second-key-123456"
    assert stat.S_IMODE(config.GEMINI_KEY_FILE.stat().st_mode) == 0o600
    config.Settings(agent_port=9000).save()
    # Nothing is left beside the files, and a writer that fails leaves the old content.
    assert sorted(p.name for p in config.STATE_DIR.iterdir()) == ["gemini-api-key", "settings.json"]
    with pytest.raises(TypeError):
        config.write_atomic(config.SETTINGS_FILE, None)
    assert config.Settings.load().agent_port == 9000
    assert sorted(p.name for p in config.STATE_DIR.iterdir()) == ["gemini-api-key", "settings.json"]


def test_many_writers_never_leave_a_half_written_settings_file():
    def write(port):
        for _ in range(40):
            config.Settings(agent_port=port).save()

    threads = [threading.Thread(target=write, args=(9000 + n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    seen = set()
    while any(thread.is_alive() for thread in threads):
        seen.add(config.Settings.load().agent_port)
    for thread in threads:
        thread.join()
    # A reader finds either nothing yet or a whole file, never a default from a file cut short mid-write.
    assert seen <= {0, 9000, 9001, 9002, 9003}
    assert config.Settings.load().agent_port in {9000, 9001, 9002, 9003}


def test_the_lessons_keep_a_gemini_model_whatever_the_tutor_uses():
    assert config.lesson_model(config.Settings(tutor_model="gemini-x")) == "gemini-x"
    assert config.lesson_model(config.Settings(tutor_provider="none", tutor_model="gemini-x")) == "gemini-x"
    assert config.lesson_model(config.Settings(tutor_provider="openai-compatible", tutor_model="llama3.2")) == config.DEFAULT_GEMINI_MODEL


def test_single_region_and_global_vertex_hosts_are_unchanged():
    assert modelaccess.ModelAccess("vertex", "my-project-123", "global").host == "aiplatform.googleapis.com"
    assert modelaccess.ModelAccess("vertex", "my-project-123", "us-central1").host == "us-central1-aiplatform.googleapis.com"


def test_a_color_code_inside_one_piece_and_a_plain_split_are_still_handled():
    config.save_gemini_api_key("split-secret-key-0001")
    cleaner = environment.StreamCleaner()
    out = cleaner.feed("a \x1b[31mred\x1b[0m word, key=split-sec") + cleaner.feed("ret-key-0001 end\n") + cleaner.flush()
    assert out == "a red word, key=<redacted> end\n"
    # A piece that ends in the middle of a color code shows nothing of the code, and loses no text.
    cleaner = environment.StreamCleaner()
    assert cleaner.feed("plain \x1b[3") + cleaner.feed("1mtext\x1b") + cleaner.feed("[0m done") + cleaner.flush() == "plain text done"


def test_the_record_of_running_programs_follows_them(client):
    workspace.write("agent.py", "import time\nprint('up', flush=True)\ntime.sleep(60)\n")
    job = _events(client.post("/api/run", json={"command": "python3 agent.py"}))[-1]["job"]
    record = config.STATE_DIR / "background-jobs.json"
    assert len(json.loads(record.read_text())["jobs"]) == 1
    assert client.delete(f"/api/jobs/{job['id']}").json()["running"] is False
    assert json.loads(record.read_text()) == {"owner": os.getpid(), "jobs": []}


def test_saved_check_results_of_the_wrong_shape_are_dropped_not_fatal(monkeypatch):
    """A tutor memory that was edited or cut short: the tutorial starts, and the tutor can still be asked."""
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    good = {"label": "agent.py exists", "ok": True, "detail": ""}
    (config.STATE_DIR / "tutor-memory.json").write_text(
        json.dumps({"results": {WRITE: [None, 7, {"label": "no verdict"}, {"label": 3, "ok": True}, good, {**good, "detail": None}]}})
    )
    seen = []

    class Tutor:
        async def generate(self, system, messages):
            seen.append(messages[-1].text)
            return "Fine."

    monkeypatch.setattr(ai, "provider_for", lambda settings: Tutor())
    app = create_app(TOKEN, {HOST})
    with TestClient(app, base_url=f"http://{HOST}") as test_client:
        test_client.headers[SESSION_HEADER] = test_client.post("/api/session", json={"token": TOKEN}).json()["session"]
        assert test_client.get(f"/api/steps/{WRITE}").json()["results"] == [good, good]
        assert test_client.post("/api/tutor/feedback", json={"step": WRITE}).status_code == 200
    assert seen[0].count("PASS: agent.py exists") == 2


def test_a_folder_where_a_steps_file_should_be_is_a_refusal_not_a_failure(client):
    (config.WORKSPACE_DIR / "agent.py").mkdir(parents=True)
    opened = client.get(f"/api/steps/{WRITE}")
    assert opened.status_code == 400 and "folder" in opened.json()["detail"]
    assert client.get("/api/files/agent.py").status_code == 404


def test_the_walk_asks_whether_a_proxy_is_there_without_connecting_to_it():
    """An actor's proxy contacts its actor as soon as a connection arrives, which wakes a suspended actor."""
    import importlib.util
    import socket

    spec = importlib.util.spec_from_file_location("walk", config.REPO_ROOT / "tests" / "e2e" / "walk.py")
    walk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(walk)
    server = socket.create_server(("127.0.0.1", 0))
    server.settimeout(0.3)
    port = server.getsockname()[1]
    try:
        assert walk.listening(port) is True
        with pytest.raises(TimeoutError):
            server.accept()  # nothing connected
    finally:
        server.close()
    assert walk.listening(port) is False
