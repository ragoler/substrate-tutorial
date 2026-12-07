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


"""Walks the course the way a learner would, chapter by chapter, against a running tutorial.

Start the tutorial with ./start.sh, finish cluster setup in the page, then run
this with the link start.sh printed, as an argument or in TUTORIAL_URL:

    .venv/bin/python tests/e2e/walk.py "http://127.0.0.1:8765/#token=..."

It drives the same API the page uses: it types the lessons' commands into the
console, writes the solution files, and presses "Check my work" on every step.
It needs a clean cluster; pass --reset to delete what an earlier run created.
--chapter walks one chapter, and --start begins at one step. Both take the
earlier chapters and steps as done.

With Vertex AI, or with a saved Gemini API key, the last steps talk to the real
model. With neither, the walk saves a fake key for its own use, and the final
"reply comes from the real model" check is expected to fail.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tutor import cluster, config, lessons, modelaccess, runner  # noqa: E402

FAKE_KEY = "fake-key-for-the-walk"
REAL_MODEL_CHECK = "carol's latest reply comes from the real model"
# The local port each lesson opens a proxy on, by actor. alice's command names none, and gets the first.
PROXY_PORTS = {"alice": 8000, "bob": 8001, "carol": 8002, "dave": 8003, "erin": 8004, "frank": 8005, "grace": 8006}
_PROXY_COMMAND = re.compile(r"^kubectl ate proxy actor (\S+)(?: (\d+):\d+)?(?: |$)")


def listening(port: int) -> bool:
    """Whether something listens on the port. Asked without connecting.

    An actor's proxy contacts its actor as soon as a connection arrives, and
    that wakes a suspended actor. A walk that only wanted to know whether a
    proxy is there would then fill the worker with actors nobody is using.
    """
    return runner.port_in_use(port)


class Walk:
    def __init__(self, url: str, only: list[str] | None = None, start: str = ""):
        # The chapters to walk, by id. Empty walks them all.
        self.only = only or []
        # The key of the step to begin at. The steps before it are taken as done.
        self.start = start
        parts = urlsplit(url)
        self.client = httpx.Client(base_url=f"{parts.scheme}://{parts.netloc}", timeout=900)
        token = parse_qs(parts.fragment)["token"][0]
        session = self.client.post("/api/session", json={"token": token})
        session.raise_for_status()
        self.client.headers["X-Tutor-Session"] = session.json()["session"]
        self.course = lessons.load_course()
        self.state = self.client.get("/api/state").json()
        if not self.state["cluster"]["mode"]:
            sys.exit("Set up a cluster in the page first.")
        self.settings = config.Settings.load()
        self.failures: list[str] = []
        self.access = modelaccess.resolve(self.settings)
        # The real model answers when Vertex AI is used or a real key is saved.
        self.real_model = self.access.mode == modelaccess.VERTEX or config.gemini_api_key() not in ("", FAKE_KEY)
        self.wrote_fake_key = False

    # Building blocks ---------------------------------------------------------

    def variables(self) -> dict[str, str]:
        registry = self.settings.registry
        images = {tag: cluster.pushed_image(tag, registry) or "" for tag in config.IMAGE_TAGS}
        return config.lesson_variables(self.settings, images)

    def run(self, command: str, expect_ok: bool = True) -> str:
        """Types one command into the console and returns what it printed."""
        command = lessons.substitute(command, self.variables())
        print(f"    $ {command}")
        with self.client.stream("POST", "/api/run", json={"command": command}) as response:
            if response.status_code != 200:
                response.read()
                raise SystemExit(f"console refused {command!r}: {response.text}")
            output, code = "", None
            for line in response.iter_lines():
                if not line.strip():
                    continue
                event = json.loads(line)
                if event["type"] == "out":
                    output += event["data"]
                elif event["type"] == "exit":
                    code = event["code"]
                elif event["type"] == "background":
                    code = 0 if event["job"]["running"] else event["job"]["exit_code"]
        if expect_ok and code != 0:
            print(output)
            raise SystemExit(f"{command!r} exited with {code}")
        proxy = _PROXY_COMMAND.match(command)
        if proxy and code == 0:
            # On a cluster that is far away the proxy takes a few seconds to open its port.
            # The console returns before that, and the next command would find nothing there.
            port = int(proxy.group(2) or PROXY_PORTS.get(proxy.group(1), 8000))
            deadline = time.monotonic() + 30
            while not listening(port):
                if time.monotonic() > deadline:
                    raise SystemExit(f"{command!r} did not open port {port} within 30 seconds")
                time.sleep(0.5)
        return output

    def open_missing_proxies(self) -> None:
        """Opens the lessons' proxy for every actor that exists and has none. A walk that begins
        in the middle of the course needs the ones that earlier steps would have opened."""
        existing = {a["metadata"]["name"] for a in cluster.list_actors()}
        for actor, port in PROXY_PORTS.items():
            if actor in existing and not listening(port):
                self.run(f"kubectl ate proxy actor {actor} {port}:80 -a {{{{ATESPACE}}}}")

    def write_solution(self, step: lessons.Step, name: str) -> None:
        chapter = self.course.chapter(step.chapter)
        content = lessons.learner_file(chapter, step.index, name, "solution", self.variables())
        self.client.put(f"/api/files/{name}", json={"content": content}).raise_for_status()

    def check(self, step: lessons.Step) -> dict:
        response = self.client.post("/api/check", json={"step": step.key})
        response.raise_for_status()
        return response.json()

    def expect_fail(self, step: lessons.Step) -> None:
        """A step must not pass before the learner has done it."""
        if self.check(step)["passed"]:
            self.failures.append(f"{step.key}: passed before any work was done")
            print("    !! passed before any work was done")

    def expect_pass(self, step: lessons.Step, wait: float = 0, allow: set[str] = frozenset()) -> None:
        """Presses Check my work, retrying for up to `wait` seconds while things settle."""
        deadline = time.monotonic() + wait
        while True:
            result = self.check(step)
            failed = [r for r in result["results"] if not r["ok"] and r["label"] not in allow]
            if not failed or time.monotonic() >= deadline:
                break
            time.sleep(4)
        for r in result["results"]:
            note = "" if r["ok"] else f"  <- {r['detail'][:200]}"
            print(f"    {'ok  ' if r['ok'] else 'FAIL'} {r['label']}{note}")
        if failed:
            self.failures.append(f"{step.key}: " + "; ".join(r["label"] for r in failed))

    def wait_for_golden(self, template: str) -> None:
        for _ in range(45):
            status = ((cluster.get_template(template) or {}).get("status") or {}).get("goldenSnapshotStatus") or {}
            if (status.get("goldenTag") or {}).get("name"):
                return
            if status.get("errorMessage"):
                raise SystemExit(f"golden snapshot of {template} failed: {status['errorMessage']}")
            time.sleep(2)
        raise SystemExit(f"golden snapshot of {template} did not appear")

    def chat(self, port: int, message: str) -> str:
        body = json.dumps({"message": message})
        output = self.run(f"curl -X POST localhost:{port}/chat -d '{body}'")
        print(f"      -> {output.strip()[:160]}")
        return output

    # The chapters --------------------------------------------------------------

    def walk(self) -> None:
        # In the order of the course: a chapter starts from what the one before it left.
        for chapter in self.course.chapters:
            if self.only and chapter.id not in self.only:
                continue
            print(f"\n== {chapter.title}")
            for step in chapter.exercises:
                if self.start and step.key != self.start:
                    continue
                if self.start or (self.only and step is chapter.exercises[0]):
                    # The steps before this one were not walked now, so their proxies may not be open.
                    self.open_missing_proxies()
                self.start = ""
                print(f"\n[{step.index + 1}/{len(chapter.exercises)}] {step.title}")
                self.client.get(f"/api/steps/{step.key}").raise_for_status()
                getattr(self, "step_" + step.id[3:].replace("-", "_"))(step)
        if self.wrote_fake_key:
            # Do not leave the fake key behind as if the learner had saved one.
            config.GEMINI_KEY_FILE.unlink(missing_ok=True)
        print("\n" + ("All steps passed." if not self.failures else "Failures:\n  " + "\n  ".join(self.failures)))

    def step_meet_the_cluster(self, step):
        self.expect_fail(step)
        self.run("kubectl get pods -n ate-system")
        self.run("kubectl ate get atespaces")
        self.run("kubectl ate create atespace {{ATESPACE}}")
        self.expect_pass(step)

    def _local_step(self, step):
        self.expect_fail(step)
        self.write_solution(step, "agent.py")
        self.expect_pass(step)

    step_write_the_agent = _local_step
    step_give_it_a_memory = _local_step
    step_ready_endpoint = _local_step

    def step_package_it(self, step):
        self.expect_fail(step)
        self.write_solution(step, "Dockerfile")
        self.run("docker build --platform {{PLATFORM}} -t {{REGISTRY}}/{{IMAGE_NAME}}:v1 .")
        self.run("docker push {{REGISTRY}}/{{IMAGE_NAME}}:v1")
        self.run("docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v1")
        self.expect_pass(step)

    def step_worker_pool(self, step):
        self.expect_fail(step)
        self.write_solution(step, "workerpool.yaml")
        self.run("kubectl apply -f workerpool.yaml")
        self.expect_pass(step, wait=180)
        self.run("kubectl get pods -n {{WORKER_NAMESPACE}}")
        self.run("kubectl ate get workers")

    def step_actor_template(self, step):
        self.expect_fail(step)
        self.write_solution(step, "template.yaml")
        self.run("kubectl ate create actor-template -f template.yaml")
        self.expect_pass(step, wait=90)
        self.run("kubectl ate get actor-templates -a {{ATESPACE}}")

    def step_first_actor(self, step):
        self.expect_fail(step)
        self.run("kubectl ate create actor alice -a {{ATESPACE}} --template {{TEMPLATE_V1}}")
        self.run("kubectl ate get actor alice -a {{ATESPACE}}")
        self.run("kubectl ate proxy actor alice -a {{ATESPACE}}")
        self.chat(8000, "hello from the cluster")
        self.run("kubectl ate get actor alice -a {{ATESPACE}}")
        self.run("kubectl ate get workers")
        self.run("kubectl ate logs actor alice -a {{ATESPACE}} --source=containers")
        self.expect_pass(step)

    def step_suspend_and_resume(self, step):
        self.expect_fail(step)
        self.run("curl localhost:8000/history")
        self.run("kubectl ate suspend actor alice -a {{ATESPACE}}")
        print("      " + self.run("kubectl ate get actor alice -a {{ATESPACE}}").strip().splitlines()[-1])
        self.run("kubectl ate get workers")
        reply = self.chat(8000, "are you still there?")
        if "number 2" not in reply:
            self.failures.append(f"{step.key}: the reply after the resume did not continue the count: {reply.strip()}")
        self.run("curl localhost:8000/history")
        self.expect_pass(step)

    def step_two_users(self, step):
        self.expect_fail(step)
        self.run("kubectl ate create actor bob -a {{ATESPACE}} --template {{TEMPLATE_V1}}")
        self.run("kubectl ate proxy actor bob 8001:80 -a {{ATESPACE}}")
        self.chat(8001, "I am Bob")
        self.chat(8000, "I am Alice")
        self.run("curl localhost:8001/history")
        self.run("kubectl ate get actors -a {{ATESPACE}}")
        print("      " + self.run("kubectl ate get workers").strip().splitlines()[-1])
        self.expect_pass(step)

    def step_a_real_model(self, step):
        self.expect_fail(step)
        self.write_solution(step, "agent.py")
        self.run("docker build --platform {{PLATFORM}} -t {{REGISTRY}}/{{IMAGE_NAME}}:v2 .")
        self.run("docker push {{REGISTRY}}/{{IMAGE_NAME}}:v2")
        self.expect_pass(step)

    def step_denied_by_default(self, step):
        self.expect_fail(step)
        self.write_solution(step, "template-v2.yaml")
        self.run("docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v2")
        self.run("kubectl ate create actor-template -f template-v2.yaml")
        self.wait_for_golden(config.TEMPLATE_V2)
        self.run("kubectl ate get actor-templates -a {{ATESPACE}}")
        self.run("kubectl ate create actor carol -a {{ATESPACE}} --template {{TEMPLATE_V2}}")
        self.run("kubectl ate proxy actor carol 8002:80 -a {{ATESPACE}}")
        reply = self.chat(8002, "My name is Ada. Say hello.")
        if "[model error]" not in reply or "not known" not in reply:
            self.failures.append(f"{step.key}: expected a name resolution failure, got: {reply.strip()[:200]}")
        self.expect_pass(step)

    def step_egress_policy(self, step):
        self.expect_fail(step)
        self.write_solution(step, "egress-policy.yaml")
        self.run("kubectl ate create egress-policy carol -a {{ATESPACE}} -f egress-policy.yaml")
        self.run("kubectl ate get egress-policy carol -a {{ATESPACE}} -o yaml")
        time.sleep(6)
        reply = self.chat(8002, "My name is Ada. Say hello.")
        rejection = "HTTP 401" if self.access.mode == modelaccess.VERTEX else "API key not valid"
        if rejection not in reply:
            self.failures.append(f"{step.key}: expected Google to reject the placeholder with {rejection}, got: {reply.strip()[:200]}")
        self.expect_pass(step, wait=30)

    def step_inject_the_key(self, step):
        self.expect_fail(step)
        if not self.real_model:
            self.client.post("/api/settings", json={"gemini_api_key": FAKE_KEY}).raise_for_status()
            self.wrote_fake_key = True
        self.run("kubectl create namespace {{SECRET_NAMESPACE}}")
        self.run("kubectl create secret generic {{SECRET_NAME}} -n {{SECRET_NAMESPACE}} --from-file={{SECRET_KEY}}={{CREDENTIAL_FILE}}")
        self.write_solution(step, "credential-grant.yaml")
        self.run("kubectl apply -f credential-grant.yaml")
        self.run("kubectl rollout restart deployment/k8s-credential-provider -n ate-system")
        self.write_solution(step, "egress-policy.yaml")
        self.run("kubectl ate delete egress-policy carol -a {{ATESPACE}}")
        self.run("kubectl ate create egress-policy carol -a {{ATESPACE}} -f egress-policy.yaml")
        time.sleep(12)
        for _ in range(4):
            reply = self.chat(8002, "My name is Ada. Say hello.")
            if "[model error]" not in reply or not self.real_model:
                break
            time.sleep(6)  # the provider restart and the new policy take a few seconds
        self.run("kubectl ate suspend actor carol -a {{ATESPACE}}")
        reply = self.chat(8002, "What is my name?")
        if self.real_model and "Ada" not in reply:
            self.failures.append(f"{step.key}: after the resume the model did not recall the name: {reply.strip()[:200]}")
        allow = set() if self.real_model else {REAL_MODEL_CHECK}
        self.expect_pass(step, wait=40, allow=allow)
        if not self.real_model:
            print(f"    (no real model credential: '{REAL_MODEL_CHECK}' is expected to fail)")
        elif self.access.mode == modelaccess.VERTEX:
            # Replacing the Secret is the lesson's answer to an expired token. It must keep working.
            self.run("kubectl delete secret {{SECRET_NAME}} -n {{SECRET_NAMESPACE}}")
            self.run("kubectl create secret generic {{SECRET_NAME}} -n {{SECRET_NAMESPACE}} --from-file={{SECRET_KEY}}={{CREDENTIAL_FILE}}")
            time.sleep(12)
            reply = self.chat(8002, "Say goodbye in three words.")
            if "[model error]" in reply:
                self.failures.append(f"{step.key}: the agent failed after the Secret was replaced: {reply.strip()[:200]}")

    # State that lasts ------------------------------------------------------------

    def note(self, port: int, text: str) -> None:
        self.run(f"curl -X POST localhost:{port}/notes -d '{json.dumps({'note': text})}'")

    def actor_state(self, port: int) -> dict:
        state = json.loads(self.run(f"curl localhost:{port}/state"))
        print(f"      -> {state}")
        return state

    def expect(self, step, ok: bool, what: str) -> None:
        if not ok:
            self.failures.append(f"{step.key}: {what}")
            print(f"    !! {what}")

    def build(self, tag: str) -> None:
        self.run(f"docker build --platform {{{{PLATFORM}}}} -t {{{{REGISTRY}}}}/{{{{IMAGE_NAME}}}}:{tag} .")
        self.run(f"docker push {{{{REGISTRY}}}}/{{{{IMAGE_NAME}}}}:{tag}")

    def create_template(self, step, file: str, name: str) -> None:
        self.write_solution(step, file)
        self.run(f"kubectl ate create actor-template -f {file}")
        self.wait_for_golden(name)

    def create_actor(self, name: str, template: str, port: int, tag: str = "") -> None:
        source = f" --tag {tag}" if tag else ""
        self.run(f"kubectl ate create actor {name} -a {{{{ATESPACE}}}} --template {template}{source}")
        self.run(f"kubectl ate create egress-policy {name} -a {{{{ATESPACE}}}} -f egress-policy.yaml")
        self.run(f"kubectl ate proxy actor {name} {port}:80 -a {{{{ATESPACE}}}}")
        # A new policy takes a few seconds to reach the gateway and the actor's name lookups.
        time.sleep(8)

    step_notes_in_a_file = _local_step

    def step_a_volume(self, step):
        self.expect_fail(step)
        for actor in ("alice", "bob", "carol"):
            self.run(f"kubectl ate suspend actor {actor} -a {{{{ATESPACE}}}}")
        self.build("v3")
        self.create_template(step, "template-v3.yaml", config.TEMPLATE_V3)
        self.create_actor("dave", config.TEMPLATE_V3, 8003)
        self.note(8003, "My dog is called Rex.")
        self.chat(8003, "What is my dog called?")
        self.run("kubectl ate suspend actor dave -a {{ATESPACE}}")
        notes = self.run("curl localhost:8003/notes")
        self.expect(step, "Rex" in notes, f"the note did not come back after a suspend: {notes.strip()[:200]}")
        self.expect_pass(step, wait=20)

    step_keep_the_conversation = _local_step

    def step_a_new_version(self, step):
        self.expect_fail(step)
        self.build("v4")
        self.create_template(step, "template-v4.yaml", config.TEMPLATE_V4)
        self.run("kubectl ate suspend actor dave -a {{ATESPACE}}")
        self.run("kubectl ate update actor dave --template {{TEMPLATE_V4}} -a {{ATESPACE}}")
        state = self.actor_state(8003)
        self.expect(step, state["notes"] == 1 and state["messages"] == 0, f"after the move dave should have his note and no conversation: {state}")
        reply = self.chat(8003, "What is my dog called?")
        if self.real_model:
            self.expect(step, "rex" in reply.lower(), f"the model did not use the note: {reply.strip()[:200]}")
        # A template with other volumes is refused.
        self.run("kubectl ate suspend actor dave -a {{ATESPACE}}")
        refused = self.run("kubectl ate update actor dave --template {{TEMPLATE_V2}} -a {{ATESPACE}}", expect_ok=False)
        self.expect(step, "volumes differ" in refused, f"moving dave to a template without the volume was not refused: {refused.strip()[:200]}")
        self.actor_state(8003)
        self.expect_pass(step, wait=20)

    def step_snapshot_kinds(self, step):
        self.expect_fail(step)
        self.create_template(step, "template-v4-lean.yaml", config.TEMPLATE_V4_LEAN)
        self.create_actor("erin", config.TEMPLATE_V4_LEAN, 8004)
        self.note(8004, "I live in Lisbon.")
        self.chat(8004, "Remember the number 41.")
        self.chat(8004, "Where do I live?")
        state = self.actor_state(8004)
        self.expect(step, state == {"notes": 1, "messages": 4, "answered_since_start": 2}, f"erin before the suspend: {state}")
        self.run("kubectl ate suspend actor erin -a {{ATESPACE}}")
        state = self.actor_state(8004)
        self.expect(step, state == {"notes": 1, "messages": 4, "answered_since_start": 0}, f"erin should wake with her files in a new run: {state}")
        reply = self.chat(8004, "Which number did I ask you to remember?")
        if self.real_model:
            self.expect(step, "41" in reply, f"erin lost the conversation: {reply.strip()[:200]}")
        before = self.actor_state(8003)
        self.run("kubectl ate suspend actor dave -a {{ATESPACE}}")
        after = self.actor_state(8003)
        self.expect(step, after == before, f"dave saves memory, so his run should continue: {before} then {after}")
        self.expect_pass(step, wait=20)

    # Save points and copies ------------------------------------------------------

    def step_know_your_name(self, step):
        self.expect_fail(step)
        for actor in ("dave", "erin"):
            self.run(f"kubectl ate suspend actor {actor} -a {{{{ATESPACE}}}}")
        self.write_solution(step, "agent.py")
        self.build("v5")
        self.create_template(step, "template-v5.yaml", config.TEMPLATE_V5)
        # Dave's template has one volume fewer, so he cannot move to this one.
        self.run("kubectl ate suspend actor dave -a {{ATESPACE}}")
        refused = self.run("kubectl ate update actor dave --template {{TEMPLATE_V5}} -a {{ATESPACE}}", expect_ok=False)
        self.expect(step, "volumes differ" in refused, f"moving dave to the template with one more volume was not refused: {refused.strip()[:200]}")
        self.create_actor("frank", config.TEMPLATE_V5, 8005)
        state = self.actor_state(8005)
        self.expect(step, state.get("actor") == "frank", f"frank does not know his name: {state}")
        self.expect_pass(step, wait=20)

    def step_tag_a_conversation(self, step):
        self.expect_fail(step)
        self.note(8005, "You are the support assistant for the Acme kettle. It boils one litre in two minutes.")
        self.chat(8005, "Customers will ask you about the kettle. Reply with OK.")
        self.run("kubectl ate suspend actor frank -a {{ATESPACE}} --mode=sync")
        self.run("kubectl ate create tag {{TAG_NAME}} -a {{ATESPACE}} --actor frank")
        tags = self.run("kubectl ate get tags -a {{ATESPACE}}")
        self.expect(step, config.TAG_NAME in tags, "the tag is not listed")
        self.expect_pass(step, wait=20)

    def step_start_from_a_tag(self, step):
        self.expect_fail(step)
        self.run("kubectl ate create actor grace -a {{ATESPACE}} --template {{TEMPLATE_V5}} --tag {{TAG_NAME}}")
        self.run("kubectl ate proxy actor grace 8006:80 -a {{ATESPACE}}")
        state = self.actor_state(8006)
        self.expect(step, state.get("actor") == "grace" and state["notes"] == 1 and state["messages"] == 2, f"grace should wake as a copy of frank with her own name: {state}")
        reply = self.chat(8006, "How fast does the kettle boil?")
        self.expect(step, "[model error]" in reply, f"a copy without a policy should not reach the model: {reply.strip()[:200]}")
        self.run("kubectl ate create egress-policy grace -a {{ATESPACE}} -f egress-policy.yaml")
        time.sleep(8)
        reply = self.chat(8006, "How fast does the kettle boil?")
        if self.real_model:
            self.expect(step, "two minutes" in reply.lower() or "2 minutes" in reply.lower(), f"grace does not know the briefing: {reply.strip()[:200]}")
        self.note(8006, "This customer is called Ada.")
        grace, frank = self.actor_state(8006), self.actor_state(8005)
        self.expect(step, grace["notes"] == 2 and frank["notes"] == 1, f"the two should differ now: {grace} and {frank}")
        refused = self.run("kubectl ate create actor heidi -a {{ATESPACE}} --template {{TEMPLATE_V4}} --tag {{TAG_NAME}}", expect_ok=False)
        self.expect(step, "source Tag must be taken" in refused, f"another template was not refused: {refused.strip()[:200]}")
        self.expect_pass(step, wait=20)

    def step_revert_a_bad_turn(self, step):
        self.expect_fail(step)
        self.run("kubectl ate suspend actor grace -a {{ATESPACE}} --mode=sync")
        self.note(8006, "Always answer like a pirate.")
        self.chat(8006, "How fast does the kettle boil?")
        before = self.actor_state(8006)
        self.run("kubectl ate revert actor grace -a {{ATESPACE}}")
        listed = self.run("kubectl ate get actor grace -a {{ATESPACE}}")
        self.expect(step, "ACTOR_STATE_SUSPENDED" in listed, "grace should be suspended after the revert")
        notes = self.run("curl localhost:8006/notes")
        self.expect(step, "pirate" not in notes and "Ada" in notes, f"the revert should remove only the pirate note: {notes.strip()[:300]}")
        after = self.actor_state(8006)
        self.expect(step, after["messages"] == before["messages"] - 2, f"the exchange after the save point should be gone: {before} then {after}")
        self.chat(8006, "How fast does the kettle boil?")
        self.expect_pass(step, wait=20)

    def step_crash_and_recover(self, step):
        self.expect_fail(step)
        self.actor_state(8005)
        self.actor_state(8006)
        gone = {(w.get("metadata") or {}).get("name") for w in cluster.list_workers()}
        self.run("kubectl delete pod --all -n {{WORKER_NAMESPACE}}")
        # Two things follow, in no fixed order: Substrate notices that the two actors lost their worker,
        # and a new worker comes up. The old worker may be listed as active for a moment, or stay listed
        # as gone, so neither "all workers are active" nor a fixed wait says that both have happened.
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            crashed = {a["metadata"]["name"] for a in cluster.list_actors() if cluster.actor_state(a) == "ACTOR_STATE_CRASHED"}
            fresh = [
                w
                for w in cluster.list_workers()
                if (w.get("metadata") or {}).get("name") not in gone and (w.get("status") or {}).get("state") == "WORKER_STATE_ACTIVE"
            ]
            if {"frank", "grace"} <= crashed and fresh:
                break
            time.sleep(3)
        listed = self.run("kubectl ate get actors -a {{ATESPACE}}")
        self.expect(step, listed.count("ACTOR_STATE_CRASHED") == 2, f"frank and grace should be crashed, and nobody else:\n{listed}")
        refused = self.run("curl -i localhost:8006/state")
        self.expect(step, "503" in refused and "ACTOR_STATE_CRASHED" in refused, f"a crashed actor should answer 503: {refused.strip()[:300]}")
        self.run("kubectl ate revert actor grace -a {{ATESPACE}}")
        self.run("kubectl ate revert actor frank -a {{ATESPACE}}")
        state = self.actor_state(8006)
        self.expect(step, state.get("actor") == "grace" and state["notes"] >= 1, f"grace should be back at her save point: {state}")
        self.chat(8006, "How fast does the kettle boil?")
        self.expect_pass(step, wait=20)

    # A front door for many users ---------------------------------------------------

    DOOR = f"localhost:{config.FRONT_DOOR_PORT}"

    def stop_job(self, command: str) -> str:
        """Presses the stop button of a background command, if it is running. Returns what the command printed."""
        printed = ""
        for job in self.client.get("/api/jobs").json()["jobs"]:
            if job["command"] == command:
                print(f"    (stop: {command})")
                self.client.delete(f"/api/jobs/{job['id']}").raise_for_status()
                printed += self.client.get(f"/api/jobs/{job['id']}").json()["output"]
        return printed

    def door(self, user: str, message: str) -> str:
        body = json.dumps({"message": message})
        output = self.run(f"curl -i -X POST {self.DOOR}/chat/{user} -d '{body}'")
        print(f"      -> {output.strip().splitlines()[0]} ... {output.strip().splitlines()[-1][:160]}")
        return output

    def user_states(self) -> dict[str, str]:
        return {
            a["metadata"]["name"]: cluster.actor_state(a)
            for a in cluster.list_actors()
            if a["metadata"]["name"].startswith(config.USER_PREFIX)
        }

    def restart_door(self, step) -> None:
        self.stop_job("python3 frontdoor.py")
        self.write_solution(step, "frontdoor.py")
        self.run("python3 frontdoor.py")

    def step_one_program_in_front(self, step):
        self.expect_fail(step)
        for actor in ("frank", "grace"):
            self.run(f"kubectl ate suspend actor {actor} -a {{{{ATESPACE}}}}")
        self.restart_door(step)
        reply = self.door("ada", "How fast does the kettle boil?")
        self.expect(step, " 200 " in reply.splitlines()[0], f"ada's first message was not answered: {reply.strip()[-300:]}")
        if self.real_model:
            self.expect(step, "two minutes" in reply.lower() or "2 minutes" in reply.lower(), f"ada's agent does not know the briefing: {reply.strip()[-300:]}")
        self.expect(step, f"{config.USER_PREFIX}ada" in self.user_states(), "the door made no actor for ada")
        self.run(f"curl {self.DOOR}/users")
        self.door("ada", "And how much water is that?")
        self.expect_pass(step, wait=20)

    def step_an_actor_per_user(self, step):
        self.expect_fail(step)
        self.door("ben", "My name is Ben. How fast does the kettle boil?")
        self.door("cleo", "My name is Cleo. Is the kettle loud?")
        reply = self.door("ben", "What is my name?")
        if self.real_model:
            self.expect(step, "ben" in reply.lower(), f"ben's agent lost his name: {reply.strip()[-300:]}")
        workers = self.run("kubectl ate get workers")
        self.expect(step, "3/" in workers, f"the worker should host three actors:\n{workers}")
        refused = self.door("dora", "Hello?")
        self.expect(step, " 503 " in refused.splitlines()[0] and "no worker has room" in refused, f"a fourth user should be told there is no room: {refused.strip()[-300:]}")
        self.expect_pass(step, wait=20)

    def step_suspend_the_idle(self, step):
        self.expect_fail(step)
        self.restart_door(step)
        print("    (wait for the door to suspend its idle actors)")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and "ACTOR_STATE_RUNNING" in self.user_states().values():
            time.sleep(3)
        states = self.user_states()
        self.expect(step, states and set(states.values()) == {"ACTOR_STATE_SUSPENDED"}, f"every user's actor should be suspended by now: {states}")
        self.run(f"curl {self.DOOR}/users")
        reply = self.door("dora", "Hello? How fast does the kettle boil?")
        self.expect(step, " 200 " in reply.splitlines()[0], f"dora should get in now: {reply.strip()[-300:]}")
        reply = self.door("ben", "What is my name?")
        if self.real_model:
            self.expect(step, "ben" in reply.lower(), f"ben's agent should wake with its conversation: {reply.strip()[-300:]}")
        self.expect_pass(step, wait=20)

    def step_leave_nothing_behind(self, step):
        self.expect_fail(step)
        self.restart_door(step)
        self.door("ada", "Hello again.")
        self.door("ben", "Hello again.")
        self.expect(step, "ACTOR_STATE_RUNNING" in self.user_states().values(), "ada and ben should be running before the door stops")
        printed = self.stop_job("python3 frontdoor.py")
        # The door was given time to finish, and was not cut short.
        self.expect(step, "front door closed" in printed, f"the door did not finish closing: {printed.strip()[-300:]}")
        states = self.user_states()
        self.expect(step, set(states.values()) == {"ACTOR_STATE_SUSPENDED"}, f"the door should suspend its actors on the way out: {states}")
        self.run("python3 frontdoor.py")
        deleted = self.run(f"curl -i -X DELETE {self.DOOR}/users/dora")
        self.expect(step, " 200 " in deleted.splitlines()[0], f"dora could not be deleted: {deleted.strip()[-200:]}")
        self.expect(step, f"{config.USER_PREFIX}dora" not in self.user_states(), "dora's actor is still there")
        self.expect_pass(step, wait=20)
        self.stop_job("python3 frontdoor.py")

    # Cleaning up ---------------------------------------------------------------

    def reset(self) -> None:
        """Deletes what a walk creates, on the cluster and in the tutorial's state."""
        print("Resetting the cluster and the workspace ...")
        for job in self.client.get("/api/jobs").json()["jobs"]:
            self.client.delete(f"/api/jobs/{job['id']}")
        # Every chapter's actors, then the tag they may borrow, then the templates, whose golden tags go with them.
        for actor in cluster.list_actors():
            cluster.ate("delete", "actor", actor["metadata"]["name"], "-a", config.ATESPACE)
        deadline = time.monotonic() + 60
        while cluster.list_actors() and time.monotonic() < deadline:
            time.sleep(2)
        cluster.ate("delete", "tag", config.TAG_NAME, "-a", config.ATESPACE)

        def templates() -> list[dict]:
            return (cluster.ate_json("get", "actor-templates", "-a", config.ATESPACE) or {}).get("actorTemplates") or []

        for template in templates():
            cluster.ate("delete", "actor-template", template["metadata"]["name"], "-a", config.ATESPACE)
        # An atespace can be deleted only once it is empty, and the deletes above take a moment to finish.
        deadline = time.monotonic() + 60
        while templates() and time.monotonic() < deadline:
            time.sleep(2)
        while cluster.atespace_exists(config.ATESPACE):
            deleted = cluster.ate("delete", "atespace", config.ATESPACE)
            if deleted.returncode == 0:
                break
            if time.monotonic() > deadline + 60:
                raise SystemExit(f"could not delete atespace {config.ATESPACE}: {cluster.error_text(deleted)}")
            time.sleep(3)
        cluster.kubectl("delete", "namespace", config.WORKER_NAMESPACE, config.SECRET_NAMESPACE, "--ignore-not-found", timeout=180)
        empty = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: k8s-credential-provider-namespace-policy\n  namespace: ate-system\ndata:\n  namespace-policy.yaml: |\n    policies: []\n"
        path = config.STATE_DIR / "empty-grant.yaml"
        path.write_text(empty)
        cluster.kubectl("apply", "-f", str(path))
        path.unlink()
        cluster.kubectl("rollout", "restart", "deployment/k8s-credential-provider", "-n", "ate-system")
        for name in self.client.get("/api/files").json()["files"]:
            (config.WORKSPACE_DIR / name).unlink()
        # What the agent wrote when it ran on this machine.
        shutil.rmtree(config.WORKSPACE_DIR / "data", ignore_errors=True)
        config.PROGRESS_FILE.unlink(missing_ok=True)
        config.VERTEX_TOKEN_FILE.unlink(missing_ok=True)
        if config.gemini_api_key() == FAKE_KEY:
            config.GEMINI_KEY_FILE.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", nargs="?", default=os.environ.get("TUTORIAL_URL"), help="the link ./start.sh printed; TUTORIAL_URL also works")
    parser.add_argument("--reset", action="store_true", help="delete what an earlier walk created, then walk")
    parser.add_argument("--reset-only", action="store_true", help="delete what an earlier walk created, and stop")
    parser.add_argument("--start", default="", help="begin at this step, named by its key, chapter/step. The steps before it are taken as done.")
    parser.add_argument("--chapter", action="append", default=[], help="walk only this chapter, by its id; may be given more than once. It starts from what the chapters before it left.")
    args = parser.parse_args()
    if not args.url:
        parser.error("give the link ./start.sh printed, as an argument or in TUTORIAL_URL")
    config.load_env_file()
    walk = Walk(args.url, args.chapter, args.start)
    if args.reset or args.reset_only:
        walk.reset()
    if not args.reset_only:
        walk.walk()
        sys.exit(1 if walk.failures else 0)


if __name__ == "__main__":
    main()
