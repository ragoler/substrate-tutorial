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


"""Checks for the beginner chapter, one per step."""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yaml

from .. import cluster, config, modelaccess, workspace
from ..config import Settings
from ..localapp import ActorProxy, LocalAgent, LocalAgentError
from . import Results, check

MODEL_ERROR_PREFIX = "[model error]"
CREDENTIAL_URI = (
    f"ate-secret://k8s.io/default/{config.SECRET_NAMESPACE}/{config.SECRET_NAME}/{config.SECRET_KEY}"
)
GRANT_CONFIGMAP = "k8s-credential-provider-namespace-policy"
STARTS_LABEL = "agent.py starts and listens on the port in the PORT environment variable"
# The size of one agent in the course's templates.
_AGENT_CPU = 250
_AGENT_MEMORY = 268435456


# Helpers ---------------------------------------------------------------------


def _agent_source(results: Results) -> bool:
    """Checks agent.py exists and compiles. Returns False when later tests cannot run."""
    source = workspace.read_or_empty("agent.py")
    if not results.expect("agent.py exists", source.strip(), "Open agent.py in the editor and write the agent there."):
        return False
    try:
        compile(source, "agent.py", "exec")
    except SyntaxError as err:
        results.fail("agent.py is valid Python", f"Line {err.lineno}: {err.msg}.")
        return False
    return True


def _seen(status: int, body: object, agent: LocalAgent | None = None) -> str:
    """Describes what a request returned, for a failed expectation."""
    if status == 0:
        text = f"The request failed: {body}."
    else:
        text = f"Got status {status} with body {json.dumps(body)[:300]}."
    if agent and status in (0, 500):
        lines = agent.output().strip().splitlines()
        if lines:
            # A traceback ends with the error itself, so the last lines say the most.
            tail = "\n".join(lines[-6:]).replace(f"{config.WORKSPACE_DIR}/", "")
            text += f"\nThe agent printed, at the end:\n{tail}"
    return text


def _is_history(body: object) -> bool:
    return (
        isinstance(body, dict)
        and isinstance(body.get("history"), list)
        and all(isinstance(e, dict) and e.get("role") in ("user", "agent") and isinstance(e.get("text"), str) for e in body["history"])
    )


def _actor_history(name: str) -> tuple[list[dict] | None, str]:
    """Reads a running actor's history through a temporary proxy."""
    try:
        with ActorProxy(name) as proxy:
            status, body = proxy.request("GET", "/history")
    except LocalAgentError as err:
        return None, str(err)
    if status != 200 or not _is_history(body):
        return None, _seen(status, body)
    return body["history"], ""


def _last_agent_text(history: list[dict]) -> str:
    return next((e["text"] for e in reversed(history) if e["role"] == "agent"), "")


def _expect_running(results: Results, name: str, actor: dict | None) -> bool:
    state = cluster.actor_state(actor)
    return results.expect(
        f"Actor {name} is running",
        state == "ACTOR_STATE_RUNNING",
        f"It is {state or 'missing'}. Send it a message through its proxy, which resumes it.",
    )


def _container(template: dict) -> dict:
    containers = template.get("containers") or [{}]
    return containers[0]


def _active_worker_matches(selector: dict) -> bool:
    """True when some active worker carries every label the selector asks for."""
    for worker in cluster.list_workers():
        labels = worker.get("labels") or {}
        active = (worker.get("status") or {}).get("state") == "WORKER_STATE_ACTIVE"
        if active and all(labels.get(key) == value for key, value in selector.items()):
            return True
    return False


def _expect_template_basics(results: Results, template: dict, name: str, image: str | None, tag: str) -> None:
    container = _container(template)
    results.expect(
        f"Template {name} runs the image you pushed as {config.IMAGE_NAME}:{tag}",
        image and container.get("image") == image,
        f"The template runs {container.get('image')!r}, but the pushed image is {image!r}. "
        "Templates are immutable: delete it, fix the file, and create it again.",
    )
    probe = (container.get("wakeupProbe") or {}).get("httpGet") or {}
    results.expect(
        "The container has a wakeupProbe on /readyz, port 80",
        probe.get("path") == "/readyz" and probe.get("port") == 80,
        f"Found httpGet {probe or 'missing'}.",
    )
    selector = (template.get("workerSelector") or {}).get("matchLabels") or {}
    results.expect(
        f"workerSelector matches the pool label {config.POOL_LABEL_KEY}: {config.POOL_LABEL_VALUE}",
        selector.get(config.POOL_LABEL_KEY) == config.POOL_LABEL_VALUE,
        f"Found matchLabels {selector or 'missing'}.",
    )
    status = (template.get("status") or {}).get("goldenSnapshotStatus") or {}
    if status.get("errorMessage"):
        results.fail("The golden snapshot is built", f"Substrate reported: {status['errorMessage']}")
    else:
        built = (status.get("goldenTag") or {}).get("name")
        detail = "It is still building. Wait a few seconds and check again."
        if not built and not _active_worker_matches(selector):
            # Substrate reports no error for this: the build simply waits for a worker.
            detail = (
                "No active worker matches this template's workerSelector, so Substrate has nowhere to build the "
                "snapshot. Compare the selector with your pool's labels, and look at the workers with: "
                "kubectl ate get workers"
            )
        results.expect("The golden snapshot is built", built, detail)


# Part 1: basics ---------------------------------------------------------------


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
    if not _agent_source(results):
        return results
    try:
        with LocalAgent() as agent:
            results.expect(STARTS_LABEL, True)
            status, body = agent.request("POST", "/chat", {"message": "hello"})
            results.expect(
                'POST /chat answers 200 with JSON like {"reply": "..."}',
                status == 200 and isinstance(body, dict) and isinstance(body.get("reply"), str) and body["reply"].strip(),
                _seen(status, body, agent),
            )
            status, body = agent.request("POST", "/somewhere-else", {"message": "hello"})
            results.expect("POST to any other path answers 404", status == 404, _seen(status, body, agent))
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
    return results


@check("give_it_a_memory")
def give_it_a_memory(settings: Settings) -> Results:
    results = Results()
    if not _agent_source(results):
        return results
    try:
        with LocalAgent() as agent:
            status, first = agent.request("POST", "/chat", {"message": "first message"})
            status2, second = agent.request("POST", "/chat", {"message": "second message"})
            if not results.expect(
                "POST /chat still answers with a reply",
                status == 200 and status2 == 200 and isinstance(first, dict) and isinstance(second, dict),
                _seen(status2, second, agent),
            ):
                return results
            status, body = agent.request("GET", "/history")
            if not results.expect(
                'GET /history answers 200 with {"history": [{"role": ..., "text": ...}, ...]}',
                status == 200 and _is_history(body),
                _seen(status, body, agent),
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
        with LocalAgent() as agent:
            status, body = agent.request("GET", "/history")
            results.expect(
                "The history lives only in process memory: a restarted agent starts empty",
                status == 200 and _is_history(body) and body["history"] == [],
                "A fresh copy of the agent already had history. Keep it in a plain Python list, "
                "not in a file. Substrate will preserve the memory for you.",
            )
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
    return results


@check("ready_endpoint")
def ready_endpoint(settings: Settings) -> Results:
    results = Results()
    if not _agent_source(results):
        return results
    try:
        with LocalAgent() as agent:
            status, body = agent.request("GET", "/readyz")
            results.expect("GET /readyz answers 200", status == 200, _seen(status, body, agent))
            status, body = agent.request("GET", "/history")
            results.expect(
                "Readiness probes leave the history empty",
                status == 200 and _is_history(body) and body["history"] == [],
                _seen(status, body, agent),
            )
            status, body = agent.request("GET", "/somewhere-else")
            results.expect("GET of any other path answers 404", status == 404, _seen(status, body, agent))
            status, body = agent.request("POST", "/chat", {"message": "still there?"})
            results.expect("POST /chat still works", status == 200 and isinstance(body, dict) and body.get("reply"), _seen(status, body, agent))
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
    return results


def _expect_pushed(results: Results, settings: Settings, tag: str) -> str | None:
    registry = settings.registry or config.KIND_REGISTRY
    reference = f"{registry}/{config.IMAGE_NAME}:{tag}"
    built = cluster.run(["docker", "inspect", "--format", "{{.Id}}", reference]).returncode == 0
    if not results.expect(f"The image {reference} is built", built, f"Build it with docker build and the tag {reference}."):
        return None
    image = cluster.pushed_image(tag, registry)
    results.expect(
        f"The image is pushed to {registry}",
        image,
        f"Push it with: docker push {reference}",
    )
    return image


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
    _expect_pushed(results, settings, "v1")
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
    capacity = (active[0].get("status") or {}).get("capacity") or {}
    results.expect(
        "A worker has room for three agents: 1 CPU and 1Gi of memory",
        int(capacity.get("cpuMillicores", 0)) >= 3 * _AGENT_CPU and int(capacity.get("memoryBytes", 0)) >= 3 * _AGENT_MEMORY,
        f"The worker offers {capacity.get('cpuMillicores', 0)} millicores and {capacity.get('memoryBytes', 0)} bytes of memory. "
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
    _expect_template_basics(results, template, config.TEMPLATE_V1, image, "v1")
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
    if not _expect_running(results, "alice", actor):
        return results
    history, error = _actor_history("alice")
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
    if not _expect_running(results, "alice", actor):
        return results
    history, error = _actor_history("alice")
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
        if not _expect_running(results, name, actor):
            return results
        history, error = _actor_history(name)
        if not results.expect(f"{name} has answered at least one message", history, error or "Its history is empty."):
            return results
        histories[name] = history
    results.expect(
        "alice and bob remember different conversations",
        histories["alice"] != histories["bob"],
        "Both histories are identical. Send each of them a different message.",
    )
    return results


# Part 2: a real model ----------------------------------------------------------


class _FakeModel:
    """A stand-in for the Gemini API that records what the agent sends."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                try:
                    body = json.loads(raw)
                except json.JSONDecodeError:
                    body = None
                fake.requests.append({"headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                if isinstance(body, dict) and "please fail" in json.dumps(body):
                    self._send(500, {"error": {"message": "the fake model was asked to fail"}})
                    return
                reply = f"fake reply {len(fake.requests)}"
                self._send(200, {"candidates": [{"content": {"role": "model", "parts": [{"text": reply}]}}]})

            def _send(self, status: int, payload: dict) -> None:
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/v1beta/models/fake:generateContent"

    def __enter__(self) -> "_FakeModel":
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()


def _texts(contents: object) -> list[tuple[str, str]]:
    """Flattens Gemini `contents` into (role, text) pairs."""
    pairs = []
    for content in contents if isinstance(contents, list) else []:
        parts = content.get("parts") if isinstance(content, dict) else None
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)) if isinstance(parts, list) else ""
        pairs.append((content.get("role", "") if isinstance(content, dict) else "", text))
    return pairs


@check("a_real_model")
def a_real_model(settings: Settings) -> Results:
    results = Results()
    if not _agent_source(results):
        return results
    access = modelaccess.resolve(settings)
    header = access.header.lower()
    variable = access.credential_env
    try:
        with _FakeModel() as model:
            with LocalAgent(env={"MODEL_URL": model.url}) as agent:
                status, body = agent.request("POST", "/chat", {"message": "my name is Ada"})
                if not results.expect(
                    "The agent sends each message to the model at MODEL_URL",
                    len(model.requests) == 1,
                    f"The model received {len(model.requests)} requests. " + _seen(status, body, agent),
                ):
                    return results
                results.expect(
                    "The reply is the text the model returned",
                    status == 200 and isinstance(body, dict) and body.get("reply") == "fake reply 1",
                    _seen(status, body, agent),
                )
                sent = model.requests[0]["headers"].get(header)
                expected = f"{access.header_prefix}placeholder"
                results.expect(
                    f"Without {variable} in the environment, the {access.header} header is {expected!r}",
                    sent == expected,
                    f"The header was {sent!r}.",
                )
                agent.request("POST", "/chat", {"message": "what is my name?"})
                pairs = _texts((model.requests[-1]["body"] or {}).get("contents"))
                results.expect(
                    "The second request carries the whole conversation: user, model, user",
                    [role for role, _ in pairs] == ["user", "model", "user"]
                    and pairs[0][1] == "my name is Ada"
                    and pairs[1][1] == "fake reply 1"
                    and pairs[2][1] == "what is my name?",
                    f"The model received these (role, text) pairs: {pairs}. If a message appears twice, it was "
                    "already in history when you added it to contents.",
                )
                status, body = agent.request("GET", "/history")
                expected = [
                    {"role": "user", "text": "my name is Ada"},
                    {"role": "agent", "text": "fake reply 1"},
                    {"role": "user", "text": "what is my name?"},
                    {"role": "agent", "text": "fake reply 2"},
                ]
                results.expect(
                    'The history is recorded as before, in {"role": "user" or "agent", "text": ...} entries',
                    status == 200 and isinstance(body, dict) and body.get("history") == expected,
                    f"Expected {json.dumps(expected)} but GET /history gave {json.dumps(body)[:500]}. "
                    "Later steps read the history in this shape. Keep it, and build the list for the model separately.",
                )
                status, body = agent.request("POST", "/chat", {"message": "please fail"})
                results.expect(
                    f"When the model call fails, the reply starts with {MODEL_ERROR_PREFIX}",
                    status == 200 and isinstance(body, dict) and str(body.get("reply", "")).startswith(MODEL_ERROR_PREFIX),
                    _seen(status, body, agent),
                )
            with LocalAgent(env={"MODEL_URL": model.url, variable: "from-the-environment"}) as agent:
                agent.request("POST", "/chat", {"message": "hello"})
                sent = model.requests[-1]["headers"].get(header) if model.requests else None
                results.expect(
                    f"With {variable} in the environment, the header carries that value",
                    sent == f"{access.header_prefix}from-the-environment",
                    f"The header was {sent!r}.",
                )
    except LocalAgentError as err:
        results.fail(STARTS_LABEL, str(err))
        return results
    registry = settings.registry or config.KIND_REGISTRY
    v2 = _expect_pushed(results, settings, "v2")
    if v2:
        results.expect(
            "v2 is a new image, different from v1",
            v2 != cluster.pushed_image("v1", registry),
            "v2 has the same digest as v1. Rebuild after saving your changes to agent.py.",
        )
    return results


def _trust_bundle_path(template: dict) -> str | None:
    """Where the container sees the projected trust bundle file, if it is set up."""
    mounts = {m.get("name"): m.get("mountPath") for m in _container(template).get("volumeMounts") or []}
    for volume in template.get("volumes") or []:
        for source in (volume.get("systemInfo") or {}).get("dataSources") or []:
            bundle = source.get("trustBundle") or {}
            if "egress-mitm.ate.dev" in (bundle.get("names") or []) and volume.get("name") in mounts:
                return f"{mounts[volume['name']].rstrip('/')}/{bundle.get('path', '')}"
    return None


@check("denied_by_default")
def denied_by_default(settings: Settings) -> Results:
    results = Results()
    template = cluster.get_template(config.TEMPLATE_V2)
    if not results.expect(
        f"Template {config.TEMPLATE_V2} exists",
        template,
        "Create it with: kubectl ate create actor-template -f template-v2.yaml",
    ):
        return results
    image = cluster.pushed_image("v2", settings.registry or config.KIND_REGISTRY)
    _expect_template_basics(results, template, config.TEMPLATE_V2, image, "v2")
    bundle = _trust_bundle_path(template)
    results.expect(
        "The template mounts a trust bundle that includes egress-mitm.ate.dev",
        bundle,
        "Add the systemInfo volume with a trustBundle data source, and mount it in the container.",
    )
    env = {e.get("name"): e.get("value") for e in _container(template).get("env") or []}
    results.expect(
        "SSL_CERT_FILE points at the trust bundle file",
        bundle and env.get("SSL_CERT_FILE") == bundle,
        f"SSL_CERT_FILE is {env.get('SSL_CERT_FILE')!r}, and the bundle file is at {bundle!r}.",
    )
    results.expect(
        "The template holds no credential for the model",
        not {"GEMINI_API_KEY", "GOOGLE_API_KEY", "VERTEX_ACCESS_TOKEN"} & env.keys(),
        "Remove the credential from env. Templates and snapshots are no place for secrets.",
    )
    actor = cluster.get_actor("carol")
    if not results.expect(
        "Actor carol exists",
        actor,
        f"Create it with: kubectl ate create actor carol -a {config.ATESPACE} --template {config.TEMPLATE_V2}",
    ):
        return results
    results.expect(
        f"carol was created from template {config.TEMPLATE_V2}",
        (actor.get("actorTemplate") or {}).get("name") == config.TEMPLATE_V2,
        f"It uses template {(actor.get('actorTemplate') or {}).get('name')!r}.",
    )
    if not _expect_running(results, "carol", actor):
        return results
    history, error = _actor_history("carol")
    results.expect(
        "You sent carol a message and saw the model call fail",
        history and any(e["role"] == "agent" and e["text"].startswith(MODEL_ERROR_PREFIX) for e in history),
        error or "Send carol a message through its proxy and read the reply.",
    )
    return results


def _model_rule(policy: dict | None, host: str) -> dict | None:
    """The https rule that allows the model's host, if the policy has one."""
    for rule in (policy or {}).get("rules") or []:
        https = rule.get("https") or {}
        if host in (https.get("hostnames") or []):
            return https
    return None


def _carol_last_reply(results: Results) -> str | None:
    actor = cluster.get_actor("carol")
    if not results.expect("Actor carol exists", actor, "Go back one step and create it."):
        return None
    if not _expect_running(results, "carol", actor):
        return None
    history, error = _actor_history("carol")
    if not results.expect("carol has answered at least one message", history, error or "Its history is empty."):
        return None
    return _last_agent_text(history)


@check("egress_policy")
def egress_policy(settings: Settings) -> Results:
    results = Results()
    policy = cluster.get_egress_policy("carol")
    if not results.expect(
        "carol has an egress policy",
        policy,
        f"Create it with: kubectl ate create egress-policy carol -a {config.ATESPACE} -f egress-policy.yaml",
    ):
        return results
    host = modelaccess.resolve(settings).host
    if not results.expect(
        f"The policy has an https rule for {host}",
        _model_rule(policy, host),
        f"Found rules {json.dumps(policy.get('rules'))[:300]}.",
    ):
        return results
    reply = _carol_last_reply(results)
    if reply is None:
        return results
    results.expect(
        "carol's latest reply shows the request now reaches Google",
        "Name or service not known" not in reply and "URLError" not in reply,
        f"The latest reply is still a network failure: {reply[:200]}\n"
        "A new policy takes a few seconds to apply. Send another message.",
    )
    return results


@check("inject_the_key")
def inject_the_key(settings: Settings) -> Results:
    results = Results()
    secret = cluster.kubectl_json("get", "secret", config.SECRET_NAME, "-n", config.SECRET_NAMESPACE)
    results.expect(
        f"Secret {config.SECRET_NAME} in namespace {config.SECRET_NAMESPACE} holds the key {config.SECRET_KEY}",
        secret and config.SECRET_KEY in (secret.get("data") or {}),
        "Create the namespace, then the Secret, with the two commands in the lesson.",
    )
    grant = cluster.kubectl_json("get", "configmap", GRANT_CONFIGMAP, "-n", "ate-system")
    try:
        policies = yaml.safe_load(((grant or {}).get("data") or {}).get("namespace-policy.yaml", "")) or {}
    except yaml.YAMLError:
        policies = {}
    entries = policies.get("policies") if isinstance(policies, dict) else None
    granted = any(
        isinstance(p, dict)
        and p.get("atespace") == config.ATESPACE
        and config.SECRET_NAMESPACE in (p.get("allowedNamespaces") or [])
        for p in (entries if isinstance(entries, list) else [])
    )
    results.expect(
        f"The credential provider lets atespace {config.ATESPACE} read Secrets in {config.SECRET_NAMESPACE}",
        granted,
        "Apply credential-grant.yaml, then restart the provider so it loads the change.",
    )
    access = modelaccess.resolve(settings)
    rule = _model_rule(cluster.get_egress_policy("carol"), access.host)
    replacements = ((rule or {}).get("effects") or {}).get("replaceHeaders") or []
    wanted = f"header {access.header}" + (f", prefix {access.header_prefix!r}" if access.header_prefix else "")
    results.expect(
        f"carol's egress policy replaces the {access.header} header with the Secret",
        any(
            r.get("header", "").lower() == access.header.lower()
            and r.get("prefix", "") == access.header_prefix
            and r.get("credentialUri") == CREDENTIAL_URI
            for r in replacements
        ),
        f"Expected a replaceHeaders entry with {wanted}, and credentialUri {CREDENTIAL_URI}. "
        f"Found {json.dumps(replacements)}.",
    )
    reply = _carol_last_reply(results)
    if reply is None:
        return results
    results.expect(
        "carol's latest reply comes from the real model",
        not reply.startswith(MODEL_ERROR_PREFIX),
        f"The latest reply is still an error: {reply[:300]}\n"
        "Policy and provider changes take a few seconds to apply. Send another message.",
    )
    results.expect(
        "carol kept the conversation across a suspend",
        cluster.actor_has_own_snapshot(cluster.get_actor("carol")),
        f"Suspend carol with: kubectl ate suspend actor carol -a {config.ATESPACE}\nThen ask it something about the earlier conversation.",
    )
    return results
