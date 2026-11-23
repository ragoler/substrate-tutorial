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


"""The API the page calls: sessions, files, the console, checks, and the tutor."""

import json
import stat

import pytest
from fastapi.testclient import TestClient

from tutor import ai, config, lessons, workspace
from tutor.app import SESSION_COOKIE, create_app

TOKEN = "test-token"
HOST = "127.0.0.1:8765"


@pytest.fixture
def client():
    app = create_app(TOKEN, {HOST})
    with TestClient(app, base_url=f"http://{HOST}") as test_client:
        test_client.cookies.set(SESSION_COOKIE, TOKEN)
        yield test_client


def _events(response):
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def test_api_needs_the_session_cookie():
    app = create_app(TOKEN, {HOST})
    with TestClient(app, base_url=f"http://{HOST}") as anonymous:
        assert anonymous.get("/api/state").status_code == 401
        assert anonymous.get("/").status_code == 401
        assert anonymous.get("/?token=wrong").status_code == 401
        response = anonymous.get(f"/?token={TOKEN}", follow_redirects=False)
        assert response.status_code == 303
        assert TOKEN in response.headers["set-cookie"] and "HttpOnly" in response.headers["set-cookie"]


def test_other_hosts_and_origins_are_refused(client):
    assert client.get("/api/state", headers={"host": "evil.example"}).status_code == 403
    assert client.post("/api/check", json={"step": "x"}, headers={"origin": "http://evil.example"}).status_code == 403
    assert client.get("/api/state", headers={"origin": f"http://{HOST}"}).status_code == 200


def test_state_lists_the_chapter_and_hides_keys(client):
    config.save_gemini_api_key("secret-key-value")
    data = client.get("/api/state").json()
    assert len(data["chapter"]["steps"]) == 14
    assert data["settings"]["has_gemini_key"] is True
    assert "secret-key-value" not in json.dumps(data)


def test_opening_a_step_creates_its_starter_files(client):
    step = client.get("/api/steps/02-write-the-agent").json()
    assert step["number"] == 2 and step["files"] == ["agent.py"] and step["hints"] == 3
    content = client.get("/api/files/agent.py").json()["content"]
    assert "TODO" in content and "Copyright" not in content
    # Opening it again keeps the learner's edits.
    client.put("/api/files/agent.py", json={"content": "mine"})
    client.get("/api/steps/02-write-the-agent")
    assert workspace.read("agent.py") == "mine"


def test_file_names_cannot_leave_the_workspace(client):
    assert client.put("/api/files/..%2Fescape", json={"content": "x"}).status_code in (400, 404)
    assert client.put("/api/files/.hidden", json={"content": "x"}).status_code == 400
    assert client.get("/api/files/missing.py").status_code == 404


def test_console_streams_output_and_refuses_other_programs(client):
    workspace.write("agent.py", "print('hi')\n")
    events = _events(client.post("/api/run", json={"command": "ls"}))
    assert events[0]["type"] == "start"
    assert "agent.py" in "".join(e["data"] for e in events if e["type"] == "out")
    assert events[-1] == {"type": "exit", "code": 0}
    refused = client.post("/api/run", json={"command": "rm -rf /"})
    assert refused.status_code == 400 and "not available" in refused.json()["detail"]


def test_background_command_is_listed_and_can_be_stopped(client):
    workspace.write("agent.py", "import time\nprint('started', flush=True)\ntime.sleep(60)\n")
    events = _events(client.post("/api/run", json={"command": "python3 agent.py"}))
    assert events[-1]["type"] == "background" and events[-1]["job"]["running"]
    assert "started" in "".join(e["data"] for e in events if e["type"] == "out")
    jobs = client.get("/api/jobs").json()["jobs"]
    assert [job["command"] for job in jobs] == ["python3 agent.py"]
    stopped = client.delete(f"/api/jobs/{jobs[0]['id']}").json()
    assert stopped["running"] is False
    assert client.get("/api/jobs").json()["jobs"] == []


def test_check_records_progress_and_gates_the_solution(client):
    client.get("/api/steps/02-write-the-agent")
    assert client.get("/api/steps/02-write-the-agent/solution").status_code == 403
    first = client.post("/api/check", json={"step": "02-write-the-agent"}).json()
    assert first["passed"] is False and first["attempts"] == 1
    client.post("/api/check", json={"step": "02-write-the-agent"})
    solution = client.get("/api/steps/02-write-the-agent/solution").json()["files"]["agent.py"]
    client.put("/api/files/agent.py", json={"content": solution})
    done = client.post("/api/check", json={"step": "02-write-the-agent"}).json()
    assert done["passed"] is True
    steps = client.get("/api/state").json()["chapter"]["steps"]
    assert steps[1]["passed"] is True and steps[0]["passed"] is False


def test_cluster_steps_need_a_cluster(client):
    response = client.post("/api/check", json={"step": "01-meet-the-cluster"})
    assert response.status_code == 409


def test_reset_restores_the_starting_files(client):
    client.get("/api/steps/02-write-the-agent")
    client.put("/api/files/agent.py", json={"content": "broken"})
    client.post("/api/steps/02-write-the-agent/reset")
    assert "TODO" in workspace.read("agent.py")


def test_hints_are_rendered_in_order(client):
    assert "self.path" in client.get("/api/steps/02-write-the-agent/hints/1").json()["html"]
    assert client.get("/api/steps/02-write-the-agent/hints/9").status_code == 404


def test_settings_save_the_key_privately(client):
    data = client.post("/api/settings", json={"gemini_api_key": " my-gemini-key \n", "tutor_model": "some-model"}).json()
    assert data["settings"]["has_gemini_key"] and data["settings"]["tutor_model"] == "some-model"
    assert data["tutor"]["available"] is True
    assert config.GEMINI_KEY_FILE.read_text() == "my-gemini-key"
    assert stat.S_IMODE(config.GEMINI_KEY_FILE.stat().st_mode) == 0o600
    assert client.post("/api/settings", json={"tutor_provider": "bogus"}).status_code == 400


class _FakeProvider:
    name = "fake"
    model = "fake-model"

    def __init__(self):
        self.calls = []

    async def generate(self, system, messages):
        self.calls.append((system, messages))
        return "Look at `do_POST`.\n\n<script>alert(1)</script>"


def test_tutor_sees_the_evidence_and_its_answer_is_escaped(client, monkeypatch):
    provider = _FakeProvider()
    monkeypatch.setattr(ai, "provider_for", lambda settings: provider)
    config.save_gemini_api_key("super-secret-key")
    client.get("/api/steps/02-write-the-agent")
    client.put("/api/files/agent.py", json={"content": "# my marker 12345\nkey = 'super-secret-key'\n"})
    client.post("/api/check", json={"step": "02-write-the-agent"})
    answer = client.post("/api/tutor/feedback", json={"step": "02-write-the-agent"}).json()
    assert "<code>do_POST</code>" in answer["html"]
    assert "<script>" not in answer["html"] and "&lt;script&gt;" in answer["html"]
    system, messages = provider.calls[0]
    assert "Agent Substrate" in system and "kubectl ate create actor-template" in system
    context = messages[0].text
    assert "my marker 12345" in context and "FAIL:" in context and 'title="Write the agent"' in context
    assert "super-secret-key" not in context and "<redacted>" in context
    # A follow-up question carries the earlier answer along.
    client.post("/api/tutor/ask", json={"step": "02-write-the-agent", "question": "Which method?"})
    _, messages = provider.calls[1]
    assert [m.role for m in messages] == ["user", "tutor", "user"]
    assert messages[-1].text == "Which method?"


def test_tutor_without_a_model_says_how_to_turn_it_on(client):
    response = client.post("/api/tutor/ask", json={"step": "02-write-the-agent", "question": "help"})
    assert response.status_code == 409 and "Gemini API key" in response.json()["detail"]


def test_every_step_page_renders(client):
    for step in lessons.load_chapter().steps:
        page = client.get(f"/api/steps/{step.id}").json()
        assert page["html"].strip() and "{{" not in page["html"].replace("{{index .RepoDigests 0}}", "")


def test_openai_compatible_provider_talks_to_a_chat_completions_api():
    import asyncio
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from tutor.ai import Message, TutorError
    from tutor.ai.openai_compat import OpenAICompatibleProvider

    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"] = self.path
            seen["auth"] = self.headers.get("Authorization")
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fail = seen["body"]["model"] == "broken"
            data = json.dumps({"error": "nope"} if fail else {"choices": [{"message": {"content": " an answer "}}]}).encode()
            self.send_response(500 if fail else 200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/v1/"
    try:
        provider = OpenAICompatibleProvider("some-model", base, "the-key")
        answer = asyncio.run(provider.generate("be brief", [Message("user", "hi"), Message("tutor", "hello"), Message("user", "why?")]))
        assert answer == "an answer"
        assert seen["path"] == "/v1/chat/completions" and seen["auth"] == "Bearer the-key"
        assert [m["role"] for m in seen["body"]["messages"]] == ["system", "user", "assistant", "user"]
        with pytest.raises(TutorError, match="500"):
            asyncio.run(OpenAICompatibleProvider("broken", base).generate("s", [Message("user", "hi")]))
    finally:
        server.shutdown()


def test_leftover_background_commands_are_stopped_on_the_next_start(client):
    import os
    import time

    from tutor import runner

    workspace.write("agent.py", "import time\ntime.sleep(120)\n")
    client.post("/api/run", json={"command": "python3 agent.py"})
    recorded = json.loads((config.STATE_DIR / "background-jobs.json").read_text())
    pid = recorded[0]["pid"]
    os.kill(pid, 0)  # it is running
    # A new run of the tutorial finds the record and stops the process.
    assert runner.reap_orphans() == 1
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        raise AssertionError("the leftover process is still running")
    assert runner.reap_orphans() == 0


def test_curl_reaches_only_this_machine():
    from tutor import runner

    for accepted in (
        "curl localhost:8000/history",
        "curl -X POST localhost:8000/chat -d '{\"message\": \"hello\"}'",
        "curl -i -H 'Content-Type: application/json' --data '{\"message\":\"http://example.com\"}' http://127.0.0.1:8080/chat",
        "curl --request=POST --max-time 5 https://localhost:8002/chat",
    ):
        runner.parse(accepted)
    for refused in (
        "curl https://example.com",
        "curl localhost:8000 localhost@evil.example",
        "curl http://localhost@evil.example/",
        "curl localhost.evil.example",
        "curl http://127.0.0.1.evil.example/",
        "curl -o out.txt localhost:8000",
        "curl -oout.txt localhost:8000",
        "curl -L localhost:8000",
        "curl --url http://evil.example",
        "curl --url=http://evil.example localhost:8000",
        "curl -x http://evil.example localhost:8000",
        "curl --resolve localhost:80:1.2.3.4 localhost",
        "curl -d @agent.py localhost:8000",
        "curl -w '%output{x}' localhost:8000",
        "curl -K config localhost:8000",
        "curl file:///etc/passwd",
        "curl ftp://localhost/",
        "curl -X",
    ):
        with pytest.raises(runner.CommandError):
            runner.parse(refused)


def test_pages_carry_security_headers(client):
    response = client.get("/api/state")
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
