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

"""Checks for the chapter "A real model", one per step."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yaml

from .. import cluster, config, modelaccess
from ..config import Settings
from ..localapp import LocalAgent, LocalAgentError
from . import Results, check
from .common import (
    CREDENTIAL_URI,
    GRANT_CONFIGMAP,
    MODEL_ERROR_PREFIX,
    STARTS_LABEL,
    actor_history,
    agent_source,
    describe_reply,
    expect_pushed,
    expect_running,
    expect_template_basics,
    first_container,
    last_agent_text,
)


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
    if not agent_source(results):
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
                    f"The model received {len(model.requests)} requests. " + describe_reply(status, body, agent),
                ):
                    return results
                results.expect(
                    "The reply is the text the model returned",
                    status == 200 and isinstance(body, dict) and body.get("reply") == "fake reply 1",
                    describe_reply(status, body, agent),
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
                    describe_reply(status, body, agent),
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
    v2 = expect_pushed(results, settings, "v2")
    if v2:
        results.expect(
            "v2 is a new image, different from v1",
            v2 != cluster.pushed_image("v1", registry),
            "v2 has the same digest as v1. Rebuild after saving your changes to agent.py.",
        )
    return results


def _trust_bundle_path(template: dict) -> str | None:
    """Where the container sees the projected trust bundle file, if it is set up."""
    mounts = {m.get("name"): m.get("mountPath") for m in first_container(template).get("volumeMounts") or []}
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
    expect_template_basics(results, template, config.TEMPLATE_V2, image, "v2")
    bundle = _trust_bundle_path(template)
    results.expect(
        "The template mounts a trust bundle that includes egress-mitm.ate.dev",
        bundle,
        "Add the systemInfo volume with a trustBundle data source, and mount it in the container.",
    )
    env = {e.get("name"): e.get("value") for e in first_container(template).get("env") or []}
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
    if not expect_running(results, "carol", actor):
        return results
    history, error = actor_history("carol")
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
    if not expect_running(results, "carol", actor):
        return None
    history, error = actor_history("carol")
    if not results.expect("carol has answered at least one message", history, error or "Its history is empty."):
        return None
    return last_agent_text(history)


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
