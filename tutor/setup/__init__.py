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


"""Getting a cluster ready: preflight checks, and the commands that install Substrate.

A setup is a list of steps. Each step is one command, run without a shell, or
a Python function for the few things that are not a command.
"""

from __future__ import annotations

import asyncio
import codecs
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Callable

from .. import config
from ..environment import clean, command_env


@dataclass
class Preflight:
    """One prerequisite and whether this machine has it."""

    name: str
    ok: bool
    detail: str = ""
    fix: str = ""


@dataclass
class Step:
    title: str
    argv: list[str] = field(default_factory=list)
    cwd: Path | None = None
    env: dict[str, str] = field(default_factory=dict)
    # Run instead of a command. Returns text to show, or raises SetupError.
    action: Callable[[], str] | None = None
    # Skip the step when this returns a reason.
    skip: Callable[[], str | None] | None = None


class SetupError(RuntimeError):
    """A setup step that cannot continue. The message is shown to the learner."""


def tool(name: str, version_args: list[str], fix: str) -> Preflight:
    """Checks that a command-line tool is installed and runs."""
    path = shutil.which(name)
    if not path:
        return Preflight(name, False, "not found on your PATH", fix)
    try:
        result = subprocess.run([name, *version_args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as err:
        return Preflight(name, False, str(err), fix)
    if result.returncode != 0:
        return Preflight(name, False, (result.stderr or result.stdout).strip()[-300:], fix)
    lines = (result.stdout or result.stderr).strip().splitlines()
    return Preflight(name, True, lines[0] if lines else "")


async def run_steps(steps: list[Step]) -> AsyncIterator[dict]:
    """Runs steps in order, yielding events for the page. Stops at the first failure."""
    for number, step in enumerate(steps, start=1):
        yield {"type": "step", "number": number, "total": len(steps), "title": step.title}
        reason = step.skip() if step.skip else None
        if reason:
            yield {"type": "out", "data": f"Skipped: {reason}\n"}
            continue
        if step.action:
            try:
                text = await asyncio.to_thread(step.action)
            except SetupError as err:
                yield {"type": "out", "data": f"{err}\n"}
                yield {"type": "done", "ok": False, "failed": step.title}
                return
            if text:
                yield {"type": "out", "data": text.rstrip() + "\n"}
            continue
        yield {"type": "out", "data": "$ " + " ".join(step.argv) + "\n"}
        try:
            process = await asyncio.create_subprocess_exec(
                *step.argv,
                cwd=step.cwd,
                env=command_env(step.env),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except FileNotFoundError:
            yield {"type": "out", "data": f"{step.argv[0]}: command not found\n"}
            yield {"type": "done", "ok": False, "failed": step.title}
            return
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        assert process.stdout
        try:
            while True:
                data = await process.stdout.read(4096)
                if not data:
                    break
                yield {"type": "out", "data": clean(decoder.decode(data))}
            code = await process.wait()
        finally:
            if process.returncode is None:
                process.kill()
        if code != 0:
            yield {"type": "out", "data": f"\nThis step failed with exit code {code}.\n"}
            yield {"type": "done", "ok": False, "failed": step.title}
            return
    yield {"type": "done", "ok": True}


def clone_substrate_step() -> Step:
    """Fetches the pinned Substrate release, which holds the installer and the CLI source."""
    return Step(
        f"Download Substrate {config.SUBSTRATE_VERSION}",
        ["git", "clone", "--depth", "1", "--branch", config.SUBSTRATE_VERSION, config.SUBSTRATE_REPO, str(config.SUBSTRATE_DIR)],
        skip=lambda: "already downloaded" if (config.SUBSTRATE_DIR / "go.mod").is_file() else None,
    )


def build_cli_step() -> Step:
    return Step(
        "Build the kubectl ate command",
        ["go", "build", "-o", str(config.BIN_DIR / "kubectl-ate"), "./cmd/kubectl-ate"],
        cwd=config.SUBSTRATE_DIR,
    )


def worker_image() -> str:
    """The released gVisor worker image, pinned by digest when the digest can be read."""
    tagged = f"{config.SUBSTRATE_IMAGE_REPO}/ateworker-gvisor:{config.SUBSTRATE_VERSION}"
    try:
        result = subprocess.run(
            ["docker", "buildx", "imagetools", "inspect", tagged, "--format", "{{.Manifest.Digest}}"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return tagged
    digest = result.stdout.strip()
    return f"{tagged}@{digest}" if result.returncode == 0 and digest.startswith("sha256:") else tagged


def verify_step() -> Step:
    def verify() -> str:
        result = subprocess.run(["kubectl", "ate", "get", "atespaces"], capture_output=True, text=True, timeout=60, env=command_env())
        if result.returncode != 0:
            raise SetupError("Substrate did not answer:\n" + (result.stderr or result.stdout).strip()[-800:])
        return "Substrate answers. Your cluster is ready."

    return Step("Check that Substrate answers", action=verify)


def base_env() -> dict[str, str]:
    """Keeps the installer's records inside the tutorial's own directory."""
    return {"ATE_RECORD_DIR": str(config.STATE_DIR / "ate-setup"), "NO_DEV_ENV": "1"}


def scrubbed(env: dict[str, str]) -> dict[str, str]:
    """Blanks installer settings the learner's shell may carry, then applies env."""
    blank = {name: "" for name in os.environ if name.startswith(("ATE_", "KO_")) or name in ("KUBECTL_CONTEXT", "VERSION", "BUCKET_NAME", "SNAPSHOT_LOCATION")}
    return {**blank, **env}
