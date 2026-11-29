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


"""The checks that run the learner's agent locally accept the solutions and reject earlier states."""

import subprocess

import pytest

from tutor import checks, cluster, config, lessons, workspace

FIRST = "your-first-actor"
MODEL = "a-real-model"
STATE = "state-that-lasts"
LOCAL_STEPS = [
    f"{FIRST}/02-write-the-agent",
    f"{FIRST}/03-give-it-a-memory",
    f"{FIRST}/04-ready-endpoint",
    f"{MODEL}/01-a-real-model",
    f"{STATE}/01-notes-in-a-file",
    f"{STATE}/03-keep-the-conversation",
]


@pytest.fixture
def course():
    return lessons.load_course()


@pytest.fixture
def pushed_images(monkeypatch):
    """Pretends the learner's images are built and pushed, without Docker."""
    monkeypatch.setattr(cluster, "run", lambda argv, timeout=30: subprocess.CompletedProcess(argv, 0, "sha256:x", ""))
    monkeypatch.setattr(cluster, "pushed_image", lambda tag, registry: f"{registry}/{config.IMAGE_NAME}@sha256:{tag}")


def _put(course, key, kind, settings=None):
    """Writes agent.py as one step starts or ends. key names the step as "chapter/step"."""
    chapter, step = course.step(key)
    variables = config.lesson_variables(settings or config.Settings())
    workspace.write("agent.py", lessons.learner_file(chapter, step.index, "agent.py", kind, variables))
    return step


@pytest.mark.parametrize("key", LOCAL_STEPS)
def test_solution_passes(course, pushed_images, key):
    step = _put(course, key, "solution")
    results = checks.run(step.check, config.Settings())
    assert results.passed, [r for r in results if not r.ok]


def test_model_step_follows_the_access_method(course, pushed_images):
    vertex = config.Settings(model_access="vertex", vertex_project="a-project")
    key = config.Settings(model_access="api-key")
    # The Vertex solution passes the Vertex check and sends a bearer token.
    step = _put(course, f"{MODEL}/01-a-real-model", "solution", vertex)
    source = workspace.read("agent.py")
    assert "aiplatform.googleapis.com/v1/projects/a-project/" in source and "VERTEX_ACCESS_TOKEN" in source
    results = checks.run(step.check, vertex)
    assert results.passed, [r for r in results if not r.ok]
    assert any("'Bearer placeholder'" in r.label for r in results)
    # The same file does not satisfy the API key check, and the other way around.
    assert not checks.run(step.check, key).passed
    _put(course, f"{MODEL}/01-a-real-model", "solution", key)
    assert checks.run(step.check, key).passed
    assert not checks.run(step.check, vertex).passed


@pytest.mark.parametrize("key", LOCAL_STEPS)
def test_start_state_fails(course, pushed_images, key):
    step = _put(course, key, "start")
    results = checks.run(step.check, config.Settings())
    assert not results.passed
    assert all(r.detail for r in results if not r.ok), "every failure explains itself"


def test_missing_file_is_reported(course):
    results = checks.run("write_the_agent", config.Settings())
    assert [r.label for r in results] == ["agent.py exists"]


def test_syntax_error_names_the_line(course):
    workspace.write("agent.py", "def broken(:\n    pass\n")
    results = checks.run("write_the_agent", config.Settings())
    assert not results.passed and "Line 1" in results[-1].detail


def test_crashing_agent_shows_its_output(course):
    workspace.write("agent.py", "raise SystemExit('boom at startup')\n")
    results = checks.run("write_the_agent", config.Settings())
    assert not results.passed and "boom at startup" in results[-1].detail


def test_history_kept_in_a_file_is_rejected(course):
    step = _put(course, f"{FIRST}/03-give-it-a-memory", "solution")
    source = workspace.read("agent.py").replace(
        "history = []",
        "import pathlib\nhistory = json.loads(pathlib.Path('h.json').read_text()) if pathlib.Path('h.json').exists() else []",
    ).replace(
        "        self.send_json(200, {\"reply\": reply})",
        "        pathlib.Path('h.json').write_text(json.dumps(history))\n        self.send_json(200, {\"reply\": reply})",
    )
    workspace.write("agent.py", source)
    results = checks.run(step.check, config.Settings())
    assert not results.passed and "process memory" in results[-1].label


def test_model_step_accepts_a_message_recorded_before_the_reply(course, pushed_images):
    # Step 3 lets the learner record the user's message before or after asking for the reply.
    step = _put(course, f"{MODEL}/01-a-real-model", "solution")
    source = workspace.read("agent.py")
    before = '        reply = think(message)\n        history.append({"role": "user", "text": message})\n'
    after = '        history.append({"role": "user", "text": message})\n        reply = think(message)\n'
    assert before in source
    workspace.write("agent.py", source.replace(before, after))
    results = checks.run(step.check, config.Settings())
    assert results.passed, [r for r in results if not r.ok]


def test_history_in_the_models_shape_is_rejected(course, pushed_images):
    # Later steps read /history as {"role": "user" or "agent", "text": ...}.
    step = _put(course, f"{MODEL}/01-a-real-model", "solution")
    source = workspace.read("agent.py")
    changed = source.replace('history.append({"role": "agent", "text": reply})', 'history.append({"role": "model", "parts": [{"text": reply}]})')
    assert changed != source
    workspace.write("agent.py", changed)
    results = checks.run(step.check, config.Settings())
    assert [r.label for r in results if not r.ok and "recorded as before" in r.label]


def test_key_in_code_is_rejected(course, pushed_images):
    step = _put(course, f"{MODEL}/01-a-real-model", "solution")
    workspace.write("agent.py", workspace.read("agent.py").replace('os.environ.get("GEMINI_API_KEY", "placeholder")', '"hard-coded-key"'))
    results = checks.run(step.check, config.Settings())
    failed = [r.label for r in results if not r.ok]
    assert any("placeholder" in label for label in failed)
