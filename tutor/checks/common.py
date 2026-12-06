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

"""What the checks of more than one chapter share."""

from __future__ import annotations

import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import cluster, config, modelaccess, workspace
from ..config import Settings
from ..localapp import ActorProxy, LocalAgent, LocalAgentError
from . import Results

MODEL_ERROR_PREFIX = "[model error]"
CREDENTIAL_URI = (
    f"ate-secret://k8s.io/default/{config.SECRET_NAMESPACE}/{config.SECRET_NAME}/{config.SECRET_KEY}"
)
GRANT_CONFIGMAP = "k8s-credential-provider-namespace-policy"
STARTS_LABEL = "agent.py starts and listens on the port in the PORT environment variable"
# The size of one agent in the course's templates.
AGENT_CPU = 250
AGENT_MEMORY = 268435456


def agent_source(results: Results) -> bool:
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


def describe_reply(status: int, body: object, agent: LocalAgent | None = None) -> str:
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


@contextlib.contextmanager
def local_agent(env: dict[str, str] | None = None):
    """Runs the learner's agent with a stand-in for the model, for a check that is not about the model.

    A later version of agent.py calls the model on every message. The stand-in
    answers it, so an earlier step's check makes no call to the real one.
    """
    with FakeModel() as model:
        with LocalAgent(env={"MODEL_URL": model.url, **(env or {})}) as agent:
            yield agent


def is_history(body: object) -> bool:
    return (
        isinstance(body, dict)
        and isinstance(body.get("history"), list)
        and all(isinstance(e, dict) and e.get("role") in ("user", "agent") and isinstance(e.get("text"), str) for e in body["history"])
    )


def actor_history(name: str) -> tuple[list[dict] | None, str]:
    """Reads a running actor's history through a temporary proxy."""
    try:
        with ActorProxy(name) as proxy:
            status, body = proxy.request("GET", "/history")
    except LocalAgentError as err:
        return None, str(err)
    if status != 200 or not is_history(body):
        return None, describe_reply(status, body)
    return body["history"], ""


def last_agent_text(history: list[dict]) -> str:
    return next((e["text"] for e in reversed(history) if e["role"] == "agent"), "")


def expect_running(results: Results, name: str, actor: dict | None) -> bool:
    state = cluster.actor_state(actor)
    if state == "ACTOR_STATE_CRASHED":
        # A crashed actor refuses to resume until it is reverted to its last saved state.
        fix = f"Revert it with: kubectl ate revert actor {name} -a {config.ATESPACE}\nThen send it a message through its proxy."
    else:
        fix = "Send it a message through its proxy, which resumes it."
    return results.expect(f"Actor {name} is running", state == "ACTOR_STATE_RUNNING", f"It is {state or 'missing'}. {fix}")


def first_container(template: dict) -> dict:
    containers = template.get("containers") or [{}]
    return containers[0]


def active_worker_matches(selector: dict) -> bool:
    """True when some active worker carries every label the selector asks for."""
    for worker in cluster.list_workers():
        labels = worker.get("labels") or {}
        active = (worker.get("status") or {}).get("state") == "WORKER_STATE_ACTIVE"
        if active and all(labels.get(key) == value for key, value in selector.items()):
            return True
    return False


def expect_template_basics(results: Results, template: dict, name: str, image: str | None, tag: str) -> None:
    container = first_container(template)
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
        if not built and not active_worker_matches(selector):
            # Substrate reports no error for this: the build simply waits for a worker.
            detail = (
                "No active worker matches this template's workerSelector, so Substrate has nowhere to build the "
                "snapshot. Compare the selector with your pool's labels, and look at the workers with: "
                "kubectl ate get workers"
            )
        results.expect("The golden snapshot is built", built, detail)


def expect_pushed(results: Results, settings: Settings, tag: str) -> str | None:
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


class FakeModel:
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

    def __enter__(self) -> "FakeModel":
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()


def texts(contents: object) -> list[tuple[str, str]]:
    """Flattens Gemini `contents` into (role, text) pairs."""
    pairs = []
    for content in contents if isinstance(contents, list) else []:
        parts = content.get("parts") if isinstance(content, dict) else None
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)) if isinstance(parts, list) else ""
        pairs.append((content.get("role", "") if isinstance(content, dict) else "", text))
    return pairs


def trust_bundle_path(template: dict) -> str | None:
    """Where the container sees the projected trust bundle file, if it is set up."""
    mounts = {m.get("name"): m.get("mountPath") for m in first_container(template).get("volumeMounts") or []}
    for volume in template.get("volumes") or []:
        for source in (volume.get("systemInfo") or {}).get("dataSources") or []:
            bundle = source.get("trustBundle") or {}
            if "egress-mitm.ate.dev" in (bundle.get("names") or []) and volume.get("name") in mounts:
                return f"{mounts[volume['name']].rstrip('/')}/{bundle.get('path', '')}"
    return None


def model_rule(policy: dict | None, host: str) -> dict | None:
    """The https rule that allows the model's host, if the policy has one."""
    for rule in (policy or {}).get("rules") or []:
        https = rule.get("https") or {}
        if host in (https.get("hostnames") or []):
            return https
    return None


def actor_request(name: str, path: str) -> tuple[int, object]:
    """Sends one GET to a running actor through a temporary proxy. Status 0 means the proxy did not open."""
    try:
        with ActorProxy(name) as proxy:
            return proxy.request("GET", path)
    except LocalAgentError as err:
        return 0, str(err)


def expect_actor(results: Results, name: str, templates: tuple[str, ...], create: str) -> dict | None:
    """Expects an actor made from one of the templates. Returns it, or nothing when later tests cannot run."""
    actor = cluster.get_actor(name)
    if not results.expect(f"Actor {name} exists", actor, f"Create it with: {create}"):
        return None
    template = (actor.get("actorTemplate") or {}).get("name", "")
    wanted = " or ".join(templates)
    if not results.expect(f"{name} uses template {wanted}", template in templates, f"It uses {template or 'no template'}."):
        return None
    return actor


def expect_egress_policy(results: Results, name: str, settings: Settings) -> bool:
    """Expects the actor to have an egress policy that lets it reach the model."""
    host = modelaccess.resolve(settings).host
    return results.expect(
        f"{name} has an egress policy that allows {host}",
        model_rule(cluster.get_egress_policy(name), host),
        "A policy belongs to one actor, so a new actor has none. Give it yours with: "
        f"kubectl ate create egress-policy {name} -a {config.ATESPACE} -f egress-policy.yaml",
    )


def data_volume_mount(template: dict) -> str | None:
    """Where the container sees its durable directory, if the template has one mounted."""
    mounts = {m.get("name"): m.get("mountPath") for m in first_container(template).get("volumeMounts") or []}
    for volume in template.get("volumes") or []:
        if "durableDir" in volume and volume.get("name") in mounts:
            return mounts[volume["name"]]
    return None


def expect_data_volume(results: Results, template: dict) -> None:
    """Expects a durable directory mounted at DATA_MOUNT, with DATA_DIR pointing at it."""
    mount = data_volume_mount(template)
    results.expect(
        f"The template has a durableDir volume mounted at {config.DATA_MOUNT}",
        mount and mount.rstrip("/") == config.DATA_MOUNT,
        f"Found {'a durable directory mounted at ' + mount if mount else 'no durableDir volume that the container mounts'}. "
        "A volume needs an entry under volumes and a mount with the same name under volumeMounts.",
    )
    env = {e.get("name"): e.get("value") for e in first_container(template).get("env") or []}
    results.expect(
        f"DATA_DIR is {config.DATA_MOUNT}, so the agent writes to the volume",
        (env.get("DATA_DIR") or "").rstrip("/") == config.DATA_MOUNT,
        f"DATA_DIR is {env.get('DATA_DIR')!r}.",
    )


def actor_name_file(template: dict) -> str | None:
    """Where the container finds the file with the actor's own name, if the template asks for one."""
    mounts = {m.get("name"): m.get("mountPath") for m in first_container(template).get("volumeMounts") or []}
    for volume in template.get("volumes") or []:
        for source in (volume.get("systemInfo") or {}).get("dataSources") or []:
            for item in (source.get("actorMetadata") or {}).get("items") or []:
                if item.get("field") == "ACTOR_METADATA_FIELD_NAME" and volume.get("name") in mounts:
                    return f"{mounts[volume['name']].rstrip('/')}/{item.get('path', '')}"
    return None
