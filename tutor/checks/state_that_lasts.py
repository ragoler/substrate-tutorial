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

"""Checks for the chapter "State that lasts", one per step."""

from __future__ import annotations

import json
import os
import tempfile

from .. import cluster, config
from ..config import Settings
from ..localapp import LocalAgent, LocalAgentError
from . import Results, check
from .common import (
    STARTS_LABEL,
    FakeModel,
    actor_request,
    agent_source,
    describe_reply,
    expect_actor,
    expect_data_volume,
    expect_egress_policy,
    expect_pushed,
    expect_running,
    expect_template_basics,
    is_history,
    texts,
)

_NOTE = "The check wrote this note."


def _notes(body: object) -> list | None:
    """The list in a {"notes": [...]} reply, or nothing when the reply has another shape."""
    notes = body.get("notes") if isinstance(body, dict) else None
    return notes if isinstance(notes, list) else None


def _on_file(directory: str, text: str) -> bool:
    """True when some file under the directory contains the text."""
    for folder, _, names in os.walk(directory):
        for name in names:
            try:
                with open(os.path.join(folder, name), errors="replace") as file:
                    if text in file.read():
                        return True
            except OSError:
                continue
    return False


@check("notes_in_a_file")
def notes_in_a_file(settings: Settings) -> Results:
    results = Results()
    if not agent_source(results):
        return results
    try:
        # A directory of the check's own, so the learner's notes are left alone.
        with tempfile.TemporaryDirectory() as data, FakeModel() as model:
            env = {"MODEL_URL": model.url, "DATA_DIR": data}
            with LocalAgent(env=env) as agent:
                status, body = agent.request("GET", "/notes")
                if not results.expect(
                    'GET /notes answers 200 with {"notes": [...]}',
                    status == 200 and _notes(body) is not None,
                    describe_reply(status, body, agent),
                ):
                    return results
                status, body = agent.request("POST", "/notes", {"note": _NOTE})
                results.expect(
                    "POST /notes adds the note and answers with all the notes",
                    status == 200 and _NOTE in (_notes(body) or []),
                    describe_reply(status, body, agent),
                )
                results.expect(
                    "The note is in a file in the directory that DATA_DIR names",
                    _on_file(data, _NOTE),
                    "No file in that directory holds the note. Keep the notes with read_notes() and add_note().",
                )
                agent.request("POST", "/chat", {"message": "hello"})
                sent = json.dumps(model.requests[-1]["body"]) if model.requests else ""
                results.expect(
                    "The model is told the notes with every message",
                    _NOTE in sent,
                    "The request to the model did not contain the note. In ask_model(), send briefing() along with the contents.",
                )
            with LocalAgent(env=env) as agent:
                status, body = agent.request("GET", "/notes")
                results.expect(
                    "The notes outlive the process: a restarted agent still has them",
                    status == 200 and _NOTE in (_notes(body) or []),
                    describe_reply(status, body, agent),
                )
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
    return results


def _template(results: Results, settings: Settings, name: str, tag: str, file: str) -> dict | None:
    """Expects a template with a pushed image and a data volume. Returns it, or nothing when it does not exist."""
    image = expect_pushed(results, settings, tag)
    template = cluster.get_template(name)
    if not results.expect(
        f"Template {name} exists in atespace {config.ATESPACE}",
        template,
        f"Create it with: kubectl ate create actor-template -f {file}",
    ):
        return None
    expect_template_basics(results, template, name, image, tag)
    expect_data_volume(results, template)
    return template


def _state(results: Results, name: str) -> dict | None:
    """Reads a running actor's /state. Records a failure and returns nothing when it has none."""
    status, body = actor_request(name, "/state")
    ok = status == 200 and isinstance(body, dict) and all(isinstance(body.get(key), int) for key in ("notes", "messages", "answered_since_start"))
    if not results.expect(
        f"{name} answers GET /state with its three numbers",
        ok,
        describe_reply(status, body) + "\nOnly version 4 of the agent has /state.",
    ):
        return None
    return body


@check("a_volume")
def a_volume(settings: Settings) -> Results:
    results = Results()
    if not _template(results, settings, config.TEMPLATE_V3, "v3", "template-v3.yaml"):
        return results
    # Dave moves to version 4 two steps later. This step is still done then.
    actor = expect_actor(
        results,
        "dave",
        (config.TEMPLATE_V3, config.TEMPLATE_V4),
        f"kubectl ate create actor dave -a {config.ATESPACE} --template {config.TEMPLATE_V3}",
    )
    if not actor:
        return results
    expect_egress_policy(results, "dave", settings)
    results.expect(
        "dave has been suspended at least once",
        cluster.actor_has_own_snapshot(actor),
        f"Suspend him with: kubectl ate suspend actor dave -a {config.ATESPACE}\nThen send him a message.",
    )
    if not expect_running(results, "dave", actor):
        return results
    status, body = actor_request("dave", "/notes")
    results.expect(
        "dave has at least one note on his volume",
        status == 200 and _notes(body),
        describe_reply(status, body) + "\nGive him one with POST /notes through his proxy.",
    )
    return results


@check("keep_the_conversation")
def keep_the_conversation(settings: Settings) -> Results:
    results = Results()
    if not agent_source(results):
        return results
    try:
        with tempfile.TemporaryDirectory() as data, FakeModel() as model:
            env = {"MODEL_URL": model.url, "DATA_DIR": data}
            with LocalAgent(env=env) as agent:
                agent.request("POST", "/chat", {"message": "first message"})
                agent.request("POST", "/chat", {"message": "second message"})
                status, body = agent.request("GET", "/state")
                wanted = {"notes": 0, "messages": 4, "answered_since_start": 2}
                # A later version of the agent adds its name. The three numbers are what counts.
                if not results.expect(
                    f"After two messages GET /state answers {json.dumps(wanted)}",
                    status == 200 and isinstance(body, dict) and all(body.get(key) == value for key, value in wanted.items()),
                    describe_reply(status, body, agent),
                ):
                    return results
                status, before = agent.request("GET", "/history")
            with LocalAgent(env=env) as agent:
                status, after = agent.request("GET", "/history")
                results.expect(
                    "The conversation outlives the process: a restarted agent has the same history",
                    status == 200 and is_history(after) and after == before and len(after["history"]) == 4,
                    describe_reply(status, after, agent) + "\nRead the history with load_history() when the agent starts, and call save_history() after every message.",
                )
                status, body = agent.request("GET", "/state")
                results.expect(
                    "After the restart answered_since_start is 0 and messages is still 4",
                    status == 200 and isinstance(body, dict) and body.get("answered_since_start") == 0 and body.get("messages") == 4,
                    describe_reply(status, body, agent),
                )
                agent.request("POST", "/chat", {"message": "third message"})
                pairs = texts((model.requests[-1]["body"] or {}).get("contents")) if model.requests else []
                results.expect(
                    "The restarted agent sends the model the earlier conversation",
                    [role for role, _ in pairs] == ["user", "model", "user", "model", "user"] and pairs[0][1] == "first message",
                    f"The model received these (role, text) pairs: {pairs}.",
                )
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
    return results


@check("a_new_version")
def a_new_version(settings: Settings) -> Results:
    results = Results()
    template = _template(results, settings, config.TEMPLATE_V4, "v4", "template-v4.yaml")
    if not template:
        return results
    # The file comes with this line, and the next step compares this template with a leaner one.
    fidelity = (template.get("snapshotConfig") or {}).get("preferredFidelity")
    results.expect(
        f"Template {config.TEMPLATE_V4} saves memory, as template-v4.yaml came",
        fidelity == "SNAPSHOT_FIDELITY_MEMORY",
        f"It asks for {fidelity}. Version 4 keeps preferredFidelity: SNAPSHOT_FIDELITY_MEMORY. The leaner kind gets a "
        "template of its own in the next step. A template cannot be changed, so: suspend dave, delete the template with "
        f"kubectl ate delete actor-template {config.TEMPLATE_V4} -a {config.ATESPACE}, put the line back in "
        "template-v4.yaml, create the template again, and send dave a message to wake him. He finds his template by "
        "name and keeps his volume.",
    )
    registry = settings.registry or config.KIND_REGISTRY
    v4 = cluster.pushed_image("v4", registry)
    results.expect(
        "v4 is a new image, different from v3",
        v4 and v4 != cluster.pushed_image("v3", registry),
        "v4 has the same digest as v3. Rebuild after saving your changes to agent.py.",
    )
    actor = expect_actor(
        results,
        "dave",
        (config.TEMPLATE_V4,),
        f"kubectl ate create actor dave -a {config.ATESPACE} --template {config.TEMPLATE_V3}",
    )
    if not actor:
        results[-1].detail += (
            f"\nSuspend him, then move him with: kubectl ate update actor dave --template {config.TEMPLATE_V4} -a {config.ATESPACE}"
        )
        return results
    if not expect_running(results, "dave", actor):
        return results
    state = _state(results, "dave")
    if state is None:
        return results
    results.expect(
        "dave kept the note from before the move",
        state["notes"] >= 1,
        "He has no notes. The move keeps the volume, so the note was probably never on it. Give him one now.",
    )
    results.expect(
        "dave has talked since the move, so there is a conversation on his volume",
        state["messages"] >= 2,
        "His history is empty. Send him a message through his proxy.",
    )
    return results


@check("snapshot_kinds")
def snapshot_kinds(settings: Settings) -> Results:
    results = Results()
    name = config.TEMPLATE_V4_LEAN
    template = _template(results, settings, name, "v4", "template-v4-lean.yaml")
    if not template:
        return results
    fidelity = (template.get("snapshotConfig") or {}).get("preferredFidelity")
    results.expect(
        f"Template {name} asks for SNAPSHOT_FIDELITY_VOLUMES",
        fidelity == "SNAPSHOT_FIDELITY_VOLUMES",
        f"It asks for {fidelity}. Templates are immutable: delete it, fix the file, and create it again.",
    )
    actor = expect_actor(results, "erin", (name,), f"kubectl ate create actor erin -a {config.ATESPACE} --template {name}")
    if not actor:
        return results
    expect_egress_policy(results, "erin", settings)
    results.expect(
        "erin has been suspended at least once",
        cluster.actor_has_own_snapshot(actor),
        f"Suspend her with: kubectl ate suspend actor erin -a {config.ATESPACE}\nThen send her a message.",
    )
    if not expect_running(results, "erin", actor):
        return results
    state = _state(results, "erin")
    if state is None:
        return results
    results.expect(
        "erin has a conversation on her volume",
        state["messages"] >= 2,
        "Her history is empty. Send her a message before you suspend her.",
    )
    # Every answer adds two messages. Fewer answers than that means the program started again since.
    results.expect(
        "erin woke with her conversation, in a program that started from the beginning",
        state["messages"] >= 2 and state["answered_since_start"] * 2 < state["messages"],
        f"Her state is {json.dumps(state)}: she has answered every message in this one run. "
        "Suspend her after a message, then send another.",
    )
    return results
