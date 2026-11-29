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

"""Checks for the chapter "Save points and copies", one per step."""

from __future__ import annotations

import os
import tempfile

from .. import cluster, config
from ..config import Settings
from ..localapp import LocalAgent, LocalAgentError
from . import Results, check
from .common import (
    STARTS_LABEL,
    FakeModel,
    actor_name_file,
    actor_request,
    agent_source,
    describe_reply,
    expect_actor,
    expect_data_volume,
    expect_egress_policy,
    expect_pushed,
    expect_running,
    expect_template_basics,
    first_container,
)

_PIRATE = "pirate"


def _state(results: Results, name: str) -> dict | None:
    """Reads a running actor's /state. Records a failure and returns nothing when it has no name in it."""
    status, body = actor_request(name, "/state")
    ok = status == 200 and isinstance(body, dict) and isinstance(body.get("actor"), str) and isinstance(body.get("notes"), int)
    if not results.expect(
        f"{name} answers GET /state with its name and its numbers",
        ok,
        describe_reply(status, body) + "\nOnly version 5 of the agent has the name in /state.",
    ):
        return None
    return body


@check("know_your_name")
def know_your_name(settings: Settings) -> Results:
    results = Results()
    if not agent_source(results):
        return results
    try:
        with tempfile.TemporaryDirectory() as data, FakeModel() as model:
            name_file = os.path.join(data, "name")
            with open(name_file, "w") as file:
                file.write("check-actor")
            env = {"MODEL_URL": model.url, "DATA_DIR": os.path.join(data, "files")}
            with LocalAgent(env={**env, "ACTOR_NAME_FILE": name_file}) as agent:
                status, body = agent.request("GET", "/state")
                if not results.expect(
                    "GET /state names the actor from the file that ACTOR_NAME_FILE points at",
                    status == 200 and isinstance(body, dict) and body.get("actor") == "check-actor",
                    describe_reply(status, body, agent),
                ):
                    return results
            with LocalAgent(env=env) as agent:
                status, body = agent.request("GET", "/state")
                results.expect(
                    'Without that file the agent calls itself "local"',
                    status == 200 and isinstance(body, dict) and body.get("actor") == "local",
                    describe_reply(status, body, agent),
                )
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
        return results
    name = config.TEMPLATE_V5
    image = expect_pushed(results, settings, "v5")
    template = cluster.get_template(name)
    if not results.expect(
        f"Template {name} exists in atespace {config.ATESPACE}",
        template,
        "Create it with: kubectl ate create actor-template -f template-v5.yaml",
    ):
        return results
    expect_template_basics(results, template, name, image, "v5")
    expect_data_volume(results, template)
    wanted = f"{config.ACTOR_INFO_DIR}/{config.ACTOR_NAME_FILE}"
    found = actor_name_file(template)
    results.expect(
        f"The template writes the actor's name to {wanted}",
        found == wanted,
        f"Found {found or 'no mounted actorMetadata item for ACTOR_METADATA_FIELD_NAME'}. "
        "Templates are immutable: delete it, fix the file, and create it again.",
    )
    env = {e.get("name"): e.get("value") for e in first_container(template).get("env") or []}
    results.expect(
        "ACTOR_NAME_FILE points at that file",
        env.get("ACTOR_NAME_FILE") == wanted,
        f"ACTOR_NAME_FILE is {env.get('ACTOR_NAME_FILE')!r}.",
    )
    actor = expect_actor(results, "frank", (name,), f"kubectl ate create actor frank -a {config.ATESPACE} --template {name}")
    if not actor:
        return results
    expect_egress_policy(results, "frank", settings)
    if not expect_running(results, "frank", actor):
        return results
    state = _state(results, "frank")
    if state is not None:
        results.expect('frank says his name is "frank"', state["actor"] == "frank", f"He says {state['actor']!r}.")
    return results


@check("tag_a_conversation")
def tag_a_conversation(settings: Settings) -> Results:
    results = Results()
    name = config.TAG_NAME
    tag = cluster.get_tag(name)
    if not results.expect(
        f"Tag {name} exists in atespace {config.ATESPACE}",
        tag,
        f"Suspend frank, then create it with: kubectl ate create tag {name} -a {config.ATESPACE} --actor frank",
    ):
        return results
    source = (tag.get("sourceActor") or {}).get("name")
    results.expect("The tag was taken from frank", source == "frank", f"It was taken from {source!r}. Delete the tag and take it from frank.")
    snapshot = (tag.get("status") or {}).get("snapshot") or {}
    state = (snapshot.get("durableSnapshot") or {}).get("state", "")
    results.expect(
        "The tag's snapshot is in storage",
        state == "SNAPSHOT_STORAGE_STATE_COMPLETED",
        f"Its state is {state or 'unknown'}. Wait a few seconds and check again.",
    )
    template = cluster.get_template(config.TEMPLATE_V5) or {}
    taken_under = (tag.get("status") or {}).get("actorTemplateUid")
    results.expect(
        f"The snapshot was taken under template {config.TEMPLATE_V5}",
        taken_under and taken_under == (template.get("metadata") or {}).get("uid"),
        f"frank was using another template when he was tagged. Actors can only start from this tag under that template.",
    )
    results.expect(
        "The snapshot includes frank's memory",
        snapshot.get("fidelity") == "SNAPSHOT_FIDELITY_MEMORY",
        f"Its fidelity is {snapshot.get('fidelity')}.",
    )
    return results


@check("start_from_a_tag")
def start_from_a_tag(settings: Settings) -> Results:
    results = Results()
    create = f"kubectl ate create actor grace -a {config.ATESPACE} --template {config.TEMPLATE_V5} --tag {config.TAG_NAME}"
    actor = expect_actor(results, "grace", (config.TEMPLATE_V5,), create)
    if not actor:
        return results
    source = (actor.get("sourceTag") or {}).get("name")
    if not results.expect(
        f"grace was started from the tag {config.TAG_NAME}",
        source == config.TAG_NAME,
        f"She was started from {source or 'the template alone'}. Delete her and create her again with: {create}",
    ):
        return results
    expect_egress_policy(results, "grace", settings)
    if not expect_running(results, "grace", actor):
        return results
    state = _state(results, "grace")
    if state is None:
        return results
    results.expect('grace says her name is "grace", not "frank"', state["actor"] == "grace", f"She says {state['actor']!r}.")
    results.expect("grace woke with the briefing note that frank had", state["notes"] >= 1, "She has no notes.")
    # Frank's briefing was one exchange: two messages. More means she has been spoken to herself.
    results.expect(
        "grace has a conversation of her own on top of frank's",
        state["messages"] >= 4,
        f"Her history has {state['messages']} messages. Ask her something through her proxy.",
    )
    return results


def _since(events: list[dict], *, operation: str = "", state: str = "") -> list[dict]:
    return [e for e in events if (not operation or e["operation"] == operation) and (not state or e["state"] == state)]


@check("revert_a_bad_turn")
def revert_a_bad_turn(settings: Settings) -> Results:
    results = Results()
    actor = cluster.get_actor("grace")
    if not results.expect("Actor grace exists", actor, "Go back one step and create her."):
        return results
    events = cluster.actor_events("grace", uid=(actor.get("metadata") or {}).get("uid", ""))
    results.expect(
        "grace was reverted within the last hour",
        _since(events, operation="revert"),
        f"The control plane has no record of it. Revert her with: kubectl ate revert actor grace -a {config.ATESPACE}",
    )
    if not expect_running(results, "grace", actor):
        return results
    status, body = actor_request("grace", "/notes")
    notes = body.get("notes") if isinstance(body, dict) else None
    results.expect(
        "grace has her notes, without the pirate note",
        status == 200 and isinstance(notes, list) and notes and not any(_PIRATE in str(note).lower() for note in notes),
        describe_reply(status, body) + "\nThe revert goes back to her last snapshot in storage. Make that save point before the bad note.",
    )
    return results


@check("crash_and_recover")
def crash_and_recover(settings: Settings) -> Results:
    results = Results()
    actor = cluster.get_actor("grace")
    if not results.expect("Actor grace exists", actor, "Go back and create her."):
        return results
    events = cluster.actor_events("grace", uid=(actor.get("metadata") or {}).get("uid", ""))
    crashes = _since(events, state="crashed")
    results.expect(
        "grace crashed within the last hour",
        crashes,
        "The control plane has no record of it. She must be running when you delete the worker pod: "
        f"kubectl delete pod --all -n {config.WORKER_NAMESPACE}",
    )
    crashed = [a.get("metadata", {}).get("name", "") for a in cluster.list_actors() if cluster.actor_state(a) == "ACTOR_STATE_CRASHED"]
    results.expect(
        "No actor is left crashed",
        not crashed,
        f"Still crashed: {', '.join(crashed)}. Revert each with: kubectl ate revert actor NAME -a {config.ATESPACE}",
    )
    if not expect_running(results, "grace", actor):
        return results
    state = _state(results, "grace")
    if state is not None:
        results.expect("grace is back with her notes", state["notes"] >= 1, "She has no notes.")
    return results
