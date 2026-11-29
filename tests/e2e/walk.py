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

With Vertex AI, or with a saved Gemini API key, the last steps talk to the real
model. With neither, the walk saves a fake key for its own use, and the final
"reply comes from the real model" check is expected to fail.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tutor import cluster, config, lessons, modelaccess  # noqa: E402

FAKE_KEY = "fake-key-for-the-walk"
REAL_MODEL_CHECK = "carol's latest reply comes from the real model"


class Walk:
    def __init__(self, url: str):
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
        images = {tag: cluster.pushed_image(tag, registry) or "" for tag in ("v1", "v2")}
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
        return output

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
            print(f"\n== {chapter.title}")
            for step in chapter.exercises:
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

    # Cleaning up ---------------------------------------------------------------

    def reset(self) -> None:
        """Deletes what a walk creates, on the cluster and in the tutorial's state."""
        print("Resetting the cluster and the workspace ...")
        for job in self.client.get("/api/jobs").json()["jobs"]:
            self.client.delete(f"/api/jobs/{job['id']}")
        for actor in ("alice", "bob", "carol"):
            cluster.ate("delete", "actor", actor, "-a", config.ATESPACE)
        deadline = time.monotonic() + 60
        while cluster.list_actors() and time.monotonic() < deadline:
            time.sleep(2)
        for template in (config.TEMPLATE_V1, config.TEMPLATE_V2):
            cluster.ate("delete", "actor-template", template, "-a", config.ATESPACE)
        time.sleep(3)
        cluster.ate("delete", "atespace", config.ATESPACE)
        cluster.kubectl("delete", "namespace", config.WORKER_NAMESPACE, config.SECRET_NAMESPACE, "--ignore-not-found", timeout=180)
        empty = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: k8s-credential-provider-namespace-policy\n  namespace: ate-system\ndata:\n  namespace-policy.yaml: |\n    policies: []\n"
        path = config.STATE_DIR / "empty-grant.yaml"
        path.write_text(empty)
        cluster.kubectl("apply", "-f", str(path))
        path.unlink()
        cluster.kubectl("rollout", "restart", "deployment/k8s-credential-provider", "-n", "ate-system")
        for name in self.client.get("/api/files").json()["files"]:
            (config.WORKSPACE_DIR / name).unlink()
        config.PROGRESS_FILE.unlink(missing_ok=True)
        config.VERTEX_TOKEN_FILE.unlink(missing_ok=True)
        if config.gemini_api_key() == FAKE_KEY:
            config.GEMINI_KEY_FILE.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", nargs="?", default=os.environ.get("TUTORIAL_URL"), help="the link ./start.sh printed; TUTORIAL_URL also works")
    parser.add_argument("--reset", action="store_true", help="delete what an earlier walk created, then walk")
    parser.add_argument("--reset-only", action="store_true", help="delete what an earlier walk created, and stop")
    args = parser.parse_args()
    if not args.url:
        parser.error("give the link ./start.sh printed, as an argument or in TUTORIAL_URL")
    config.load_env_file()
    walk = Walk(args.url)
    if args.reset or args.reset_only:
        walk.reset()
    if not args.reset_only:
        walk.walk()
        sys.exit(1 if walk.failures else 0)


if __name__ == "__main__":
    main()
