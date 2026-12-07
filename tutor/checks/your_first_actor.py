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

"""Checks for the chapter "Your first actor", one per step."""

from __future__ import annotations

import json

from .. import cluster, config, workspace
from ..config import Settings
from ..localapp import LocalAgentError
from . import Results, check
from .common import (
    AGENT_CPU,
    AGENT_MEMORY,
    STARTS_LABEL,
    actor_history,
    agent_source,
    describe_reply,
    expect_pushed,
    expect_running,
    expect_template_basics,
    is_history,
    local_agent,
)


@check("meet_the_cluster")
def meet_the_cluster(settings: Settings) -> Results:
    results = Results()
    ok, error = cluster.reachable()
    if not results.expect("The Substrate control plane answers", ok, error or "kubectl ate could not reach it."):
        return results
    results.expect(
        f"The atespace {config.ATESPACE} exists",
        cluster.atespace_exists(config.ATESPACE),
        f"Create it with: kubectl ate create atespace {config.ATESPACE}",
    )
    return results


@check("write_the_agent")
def write_the_agent(settings: Settings) -> Results:
    results = Results()
    if not agent_source(results):
        return results
    try:
        with local_agent() as agent:
            results.expect(STARTS_LABEL, True)
            status, body = agent.request("POST", "/chat", {"message": "hello"})
            results.expect(
                'POST /chat answers 200 with JSON like {"reply": "..."}',
                status == 200 and isinstance(body, dict) and isinstance(body.get("reply"), str) and body["reply"].strip(),
                describe_reply(status, body, agent),
            )
            status, body = agent.request("POST", "/somewhere-else", {"message": "hello"})
            results.expect("POST to any other path answers 404", status == 404, describe_reply(status, body, agent))
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
    return results


@check("give_it_a_memory")
def give_it_a_memory(settings: Settings) -> Results:
    results = Results()
    if not agent_source(results):
        return results
    try:
        with local_agent() as agent:
            status, first = agent.request("POST", "/chat", {"message": "first message"})
            status2, second = agent.request("POST", "/chat", {"message": "second message"})
            first_ok = status == 200 and isinstance(first, dict)
            if not results.expect(
                "POST /chat still answers with a reply",
                first_ok and status2 == 200 and isinstance(second, dict),
                # Of the two answers, describe the one that went wrong.
                describe_reply(status2, second, agent) if first_ok else "The first message: " + describe_reply(status, first, agent),
            ):
                return results
            status, body = agent.request("GET", "/history")
            if not results.expect(
                'GET /history answers 200 with {"history": [{"role": ..., "text": ...}, ...]}',
                status == 200 and is_history(body),
                describe_reply(status, body, agent),
            ):
                return results
            history = body["history"]
            expected = [
                {"role": "user", "text": "first message"},
                {"role": "agent", "text": first.get("reply")},
                {"role": "user", "text": "second message"},
                {"role": "agent", "text": second.get("reply")},
            ]
            results.expect(
                "After two messages the history holds both messages and both replies, in order",
                history == expected,
                f"Expected {json.dumps(expected)} but got {json.dumps(history)[:500]}.",
            )
        with local_agent() as agent:
            status, body = agent.request("GET", "/history")
            results.expect(
                "The history lives only in process memory: a restarted agent starts empty",
                status == 200 and is_history(body) and body["history"] == [],
                "A fresh copy of the agent already had history. Keep it in a plain Python list, "
                "not in a file. Substrate will preserve the memory for you.",
            )
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
    return results


@check("ready_endpoint")
def ready_endpoint(settings: Settings) -> Results:
    results = Results()
    if not agent_source(results):
        return results
    try:
        with local_agent() as agent:
            status, body = agent.request("GET", "/readyz")
            results.expect("GET /readyz answers 200", status == 200, describe_reply(status, body, agent))
            status, body = agent.request("GET", "/history")
            results.expect(
                "Readiness probes leave the history empty",
                status == 200 and is_history(body) and body["history"] == [],
                describe_reply(status, body, agent),
            )
            status, body = agent.request("GET", "/somewhere-else")
            results.expect("GET of any other path answers 404", status == 404, describe_reply(status, body, agent))
            status, body = agent.request("POST", "/chat", {"message": "still there?"})
            results.expect("POST /chat still works", status == 200 and isinstance(body, dict) and body.get("reply"), describe_reply(status, body, agent))
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
    return results


@check("package_it")
def package_it(settings: Settings) -> Results:
    results = Results()
    dockerfile = workspace.read_or_empty("Dockerfile")
    if not results.expect("Dockerfile exists", dockerfile.strip(), "Open Dockerfile in the editor."):
        return results
    lines = [line.strip() for line in dockerfile.splitlines() if line.strip() and not line.strip().startswith("#")]
    results.expect(
        "The Dockerfile copies agent.py into the image",
        any(
            line.upper().startswith(("COPY", "ADD")) and ("agent.py" in line or line.split()[1:2] in (["."], ["./"]))
            for line in lines
        ),
        "Add a COPY line that puts agent.py in the image.",
    )
    results.expect(
        "The Dockerfile starts the agent",
        any(line.upper().startswith(("CMD", "ENTRYPOINT")) and "agent.py" in line for line in lines),
        'Add a CMD line that runs python agent.py, for example CMD ["python", "agent.py"].',
    )
    expect_pushed(results, settings, "v1")
    return results


@check("worker_pool")
def worker_pool(settings: Settings) -> Results:
    results = Results()
    pool = cluster.kubectl_json("get", "workerpool", config.POOL_NAME, "-n", config.WORKER_NAMESPACE)
    if not results.expect(
        f"WorkerPool {config.POOL_NAME} exists in namespace {config.WORKER_NAMESPACE}",
        pool,
        "Apply your file with: kubectl apply -f workerpool.yaml",
    ):
        return results
    labels = pool["metadata"].get("labels") or {}
    results.expect(
        f"The pool carries the label {config.POOL_LABEL_KEY}: {config.POOL_LABEL_VALUE}",
        labels.get(config.POOL_LABEL_KEY) == config.POOL_LABEL_VALUE,
        f"Found labels {labels or 'none'}. Templates find a pool by its labels.",
    )
    limits = (((pool["spec"].get("template") or {}).get("resources") or {}).get("limits")) or {}
    results.expect(
        "Each worker has CPU and memory limits, which are its capacity",
        limits.get("cpu") and limits.get("memory"),
        f"Found limits {limits or 'none'}.",
    )
    workers = [w for w in cluster.list_workers() if w.get("workerPool") == config.POOL_NAME]
    active = [w for w in workers if (w.get("status") or {}).get("state") == "WORKER_STATE_ACTIVE"]
    if not active:
        pods = cluster.kubectl("get", "pods", "-n", config.WORKER_NAMESPACE).stdout.strip()
        results.fail(
            "At least one worker is active",
            "No active worker yet. The worker pod may still be starting.\n" + (pods or "No pods found."),
        )
        return results
    results.expect("At least one worker is active", True)
    # After a change to the pool an old worker may still be listed next to the new one. One with room is enough.
    capacities = [(w.get("status") or {}).get("capacity") or {} for w in active]
    sizes = [(int(c.get("cpuMillicores") or 0), int(c.get("memoryBytes") or 0)) for c in capacities]
    cpu, memory = max(sizes)
    results.expect(
        "A worker has room for three agents: 1 CPU and 1Gi of memory",
        any(c >= 3 * AGENT_CPU and m >= 3 * AGENT_MEMORY for c, m in sizes),
        f"The largest active worker offers {cpu} millicores and {memory} bytes of memory. "
        "Set the limits to cpu \"1\" and memory 1Gi, apply the file again, and wait for the new worker.",
    )
    return results


@check("actor_template")
def actor_template(settings: Settings) -> Results:
    results = Results()
    template = cluster.get_template(config.TEMPLATE_V1)
    if not results.expect(
        f"Template {config.TEMPLATE_V1} exists in atespace {config.ATESPACE}",
        template,
        "Create it with: kubectl ate create actor-template -f template.yaml",
    ):
        return results
    image = cluster.pushed_image("v1", settings.registry or config.KIND_REGISTRY)
    expect_template_basics(results, template, config.TEMPLATE_V1, image, "v1")
    limits = (template.get("resources") or {}).get("limits") or {}
    results.expect(
        "The template sets cpuMillicores and memoryBytes limits",
        limits.get("cpuMillicores") and limits.get("memoryBytes"),
        f"Found limits {limits or 'none'}.",
    )
    return results


@check("first_actor")
def first_actor(settings: Settings) -> Results:
    results = Results()
    actor = cluster.get_actor("alice")
    if not results.expect(
        "Actor alice exists",
        actor,
        f"Create it with: kubectl ate create actor alice -a {config.ATESPACE} --template {config.TEMPLATE_V1}",
    ):
        return results
    results.expect(
        f"alice was created from template {config.TEMPLATE_V1}",
        (actor.get("actorTemplate") or {}).get("name") == config.TEMPLATE_V1,
        f"It uses template {(actor.get('actorTemplate') or {}).get('name')!r}.",
    )
    if not expect_running(results, "alice", actor):
        return results
    history, error = actor_history("alice")
    results.expect(
        "alice has answered at least one message",
        history,
        error or "Its history is empty. Send it a message with curl through the proxy.",
    )
    return results


@check("suspend_and_resume")
def suspend_and_resume(settings: Settings) -> Results:
    results = Results()
    actor = cluster.get_actor("alice")
    if not results.expect("Actor alice exists", actor, "Go back one step and create it."):
        return results
    if not results.expect(
        "alice has been suspended at least once",
        cluster.actor_has_own_snapshot(actor),
        f"Suspend it with: kubectl ate suspend actor alice -a {config.ATESPACE}",
    ):
        return results
    if not expect_running(results, "alice", actor):
        return results
    history, error = actor_history("alice")
    results.expect(
        "After the resume, alice still remembers the earlier messages",
        history and len(history) >= 4,
        error or f"Its history has {len(history or [])} entries. Send one message before the suspend and one after.",
    )
    return results


@check("two_users")
def two_users(settings: Settings) -> Results:
    results = Results()
    histories = {}
    for name in ("alice", "bob"):
        actor = cluster.get_actor(name)
        if not results.expect(
            f"Actor {name} exists",
            actor,
            f"Create it with: kubectl ate create actor {name} -a {config.ATESPACE} --template {config.TEMPLATE_V1}",
        ):
            return results
        if not expect_running(results, name, actor):
            return results
        history, error = actor_history(name)
        if not results.expect(f"{name} has answered at least one message", history, error or "Its history is empty."):
            return results
        histories[name] = history
    results.expect(
        "alice and bob remember different conversations",
        histories["alice"] != histories["bob"],
        "Both histories are identical. Send each of them a different message.",
    )
    return results
