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

import json

from .. import cluster, config, workspace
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
