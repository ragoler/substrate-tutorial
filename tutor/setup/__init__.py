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
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Callable

from .. import config
from ..environment import StreamCleaner, command_env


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


def buildx() -> Preflight:
    """Checks for Docker's buildx plugin. The checks use it to see whether an image reached the registry."""
    found = tool(
        "docker",
        ["buildx", "version"],
        "Install Docker's buildx plugin. Docker Desktop has it. On Linux it is the package docker-buildx-plugin.",
    )
    found.name = "docker buildx"
    return found


# How long a stopped step's command gets to end on its own, and then to die.
_TERMINATE_SECONDS = 5.0
_KILL_SECONDS = 3.0


async def _stop(process: asyncio.subprocess.Process) -> None:
    """Stops a step's command and everything it started, and waits until the command is gone."""
    for sig, patience in ((signal.SIGTERM, _TERMINATE_SECONDS), (signal.SIGKILL, _KILL_SECONDS)):
        try:
            # The command leads a process group of its own. What it started is in the same group.
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            break
        try:
            await asyncio.wait_for(process.wait(), patience)
        except asyncio.TimeoutError:
            pass


async def run_steps(steps: list[Step]) -> AsyncIterator[dict]:
    """Runs steps in order, yielding events for the page. Stops at the first failure."""
    for number, step in enumerate(steps, start=1):
        yield {"type": "step", "number": number, "total": len(steps), "title": step.title}
        try:
            reason = await asyncio.to_thread(step.skip) if step.skip else None
        except Exception as err:  # a skip test that cannot tell is treated as "do not skip"
            yield {"type": "out", "data": f"Could not tell whether this step is needed ({err}). Running it.\n"}
            reason = None
        if reason:
            yield {"type": "out", "data": f"Skipped: {reason}\n"}
            continue
        if step.action:
            try:
                text = await asyncio.to_thread(step.action)
            except Exception as err:  # SetupError carries a message for the learner; anything else is unexpected
                message = str(err) if isinstance(err, SetupError) else f"{type(err).__name__}: {err}"
                yield {"type": "out", "data": f"{message}\n"}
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
                # Its own process group, so stopping the step also stops what it started.
                start_new_session=True,
            )
        except FileNotFoundError:
            yield {"type": "out", "data": f"{step.argv[0]}: command not found\n"}
            yield {"type": "done", "ok": False, "failed": step.title}
            return
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        cleaner = StreamCleaner()
        assert process.stdout
        try:
            while True:
                data = await process.stdout.read(4096)
                if not data:
                    break
                text = cleaner.feed(decoder.decode(data))
                if text:
                    yield {"type": "out", "data": text}
            # The end of the output may hold half a character that was waiting for its other half.
            rest = cleaner.feed(decoder.decode(b"", final=True)) + cleaner.flush()
            if rest:
                yield {"type": "out", "data": rest}
            code = await process.wait()
        finally:
            if process.returncode is None:
                # The setup was cancelled in the middle of this command.
                await _stop(process)
        if code != 0:
            yield {"type": "out", "data": f"\nThis step failed with exit code {code}.\n"}
            yield {"type": "done", "ok": False, "failed": step.title}
            return
    yield {"type": "done", "ok": True}


class SetupRun:
    """One setup or teardown, running in the background.

    It keeps going when the page that started it goes away, and its events
    can be read again from the start, so a reopened page can pick it up.
    """

    def __init__(self, kind: str, steps: list[Step]):
        self.kind = kind
        self._steps = steps
        self._events: list[dict] = []
        self._changed = asyncio.Condition()
        self._task: asyncio.Task | None = None
        self.running = False

    def start(self) -> None:
        self.running = True
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        try:
            async for event in run_steps(self._steps):
                await self._add(event)
        except Exception as err:
            await self._add({"type": "out", "data": f"{type(err).__name__}: {err}\n"})
            await self._add({"type": "done", "ok": False, "failed": "an unexpected error"})
        finally:
            self.running = False
            async with self._changed:
                self._changed.notify_all()

    async def _add(self, event: dict) -> None:
        async with self._changed:
            self._events.append(event)
            self._changed.notify_all()

    async def stream(self) -> AsyncIterator[dict]:
        position = 0
        while True:
            async with self._changed:
                while position >= len(self._events) and self.running:
                    await self._changed.wait()
                new = self._events[position:]
                position = len(self._events)
                finished = not self.running
            for event in new:
                yield event
            if finished and position >= len(self._events):
                return

    async def cancel(self) -> None:
        """Stops the run. Returns once the command it was running, and what that started, are gone.

        A step that is a Python function cannot be interrupted. It finishes on its own.
        """
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass


def _clone_substrate() -> str:
    target = config.SUBSTRATE_DIR
    if (target / "go.mod").is_file():
        return "Already downloaded."
    if target.exists():
        # A download that stopped partway. git refuses to clone into what it left, so that goes first.
        shutil.rmtree(target)
    argv = ["git", "clone", "--depth", "1", "--branch", config.SUBSTRATE_VERSION, config.SUBSTRATE_REPO, str(target)]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as err:
        raise SetupError(f"{' '.join(argv)} failed: {err}") from None
    if result.returncode != 0:
        raise SetupError(f"{' '.join(argv)} failed:\n{(result.stderr or result.stdout).strip()[-800:]}")
    return f"Downloaded Substrate {config.SUBSTRATE_VERSION}."


def clone_substrate_step() -> Step:
    """Fetches the pinned Substrate release, which holds the installer and the CLI source."""
    return Step(f"Download Substrate {config.SUBSTRATE_VERSION}", action=_clone_substrate)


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


def verify(kubeconfig: Path | None = None) -> str:
    """Asks Substrate for its atespaces, through the tutorial's kubeconfig or through the one given."""
    env = command_env({"KUBECONFIG": str(kubeconfig)} if kubeconfig else None)
    try:
        result = subprocess.run(["kubectl", "ate", "get", "atespaces"], capture_output=True, text=True, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired) as err:
        raise SetupError(f"Substrate did not answer: {err}") from None
    if result.returncode != 0:
        raise SetupError("Substrate did not answer:\n" + (result.stderr or result.stdout).strip()[-800:])
    return "Substrate answers. Your cluster is ready."


def verify_step() -> Step:
    return Step("Check that Substrate answers", action=verify)


def base_env() -> dict[str, str]:
    """Keeps the installer's records inside the tutorial's own directory."""
    return {"ATE_RECORD_DIR": str(config.STATE_DIR / "ate-setup"), "NO_DEV_ENV": "1"}


def scrubbed(env: dict[str, str]) -> dict[str, str]:
    """Blanks installer settings the learner's shell may carry, then applies env."""
    blank = {name: "" for name in os.environ if name.startswith(("ATE_", "KO_")) or name in ("KUBECTL_CONTEXT", "VERSION", "BUCKET_NAME", "SNAPSHOT_LOCATION")}
    return {**blank, **env}
