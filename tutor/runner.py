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


"""Runs the commands the learner types in the console.

The console is not a shell. Each line is one command from a short allowlist,
started without a shell, in the workspace directory. Long-running commands,
such as the actor proxy, become background jobs.
"""

from __future__ import annotations

import asyncio
import codecs
import errno
import itertools
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from . import config, modelaccess, workspace
from .environment import StreamCleaner, command_env

_OPERATOR_CHARS = set("();<>|&")
_LOCAL_HOSTS = {"localhost", "127.0.0.1"}
_DOCKER_SUBCOMMANDS = {"build", "push", "inspect", "images", "tag"}
_KUBECTL_CLUSTER_FLAGS = ("--kubeconfig", "--context", "--cluster", "--server", "-s", "--user", "--token", "--as", "--as-group")
_CURL_DATA_OPTIONS = {"-d", "--data", "--data-raw", "--json"}
_CURL_VALUE_OPTIONS = _CURL_DATA_OPTIONS | {"-X", "--request", "-H", "--header", "-m", "--max-time"}
_CURL_FLAGS = {"-i", "--include", "-s", "--silent", "-S", "--show-error", "-v", "--verbose", "-f", "--fail", "-I", "--head", "-G", "--get"}
_MAX_OUTPUT_CHARS = 400_000
_FOREGROUND_TIMEOUT_SECONDS = 20 * 60


class CommandError(ValueError):
    """A command the console refuses. The message is shown to the learner."""


@dataclass
class Command:
    display: str
    argv: list[str]
    background: bool = False
    env: dict[str, str] = field(default_factory=dict)
    # A port on this machine the command listens on, when the runner chose it.
    port: int = 0
    # A port on this machine the command opens once it is ready, whoever chose it.
    listens: int = 0


def split(text: str) -> list[str]:
    """Splits a console line into arguments, refusing shell syntax."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError as err:
        raise CommandError(f"Could not read that command: {err}.") from err
    for token in tokens:
        if token and set(token) <= _OPERATOR_CHARS:
            raise CommandError(
                "The console runs one command at a time. Pipes, redirection, and && are not available."
            )
    return tokens


def parse(text: str) -> Command:
    """Validates a console line and returns the command to run."""
    display = text.strip()
    argv = split(display)
    if not argv:
        raise CommandError("Type a command first.")
    for arg in argv:
        if arg.startswith("$") and len(arg) > 1:
            raise CommandError(f"The console does not expand variables such as {arg}. Type the value itself.")
    program = argv[0]
    if program == "kubectl":
        return _kubectl(display, argv)
    if program == "docker":
        return _docker(display, argv)
    if program == "curl":
        return _curl(display, argv)
    if program in ("python", "python3"):
        return _python(display, argv)
    if program in ("ls", "cat"):
        return _read_only(display, argv)
    raise CommandError(
        f"{program} is not available here. The console runs kubectl, docker, curl, python3 agent.py, "
        "python3 frontdoor.py, ls, and cat."
    )


def _has_flag(args: list[str], *names: str) -> bool:
    """True when one of the flags is present, alone or as --name=value."""
    return any(arg == name or arg.startswith(name + "=") for arg in args for name in names)


def _switched_on(args: list[str], *names: str) -> bool:
    """True when one of these yes-or-no flags is given and not set to false, as in --watch=false."""
    for arg in args:
        name, has_value, value = arg.partition("=")
        if name in names and not (has_value and value.lower() in ("false", "0")):
            return True
    return False


# One-letter kubectl flags that take no value, so that others may follow them in one argument, as in -it.
_KUBECTL_SWITCH_LETTERS = set("itwARhq")
# The only flags the console accepts before the kubectl command itself.
_KUBECTL_LEADING_FLAGS = ("-n", "--namespace")


def _letters(arg: str) -> str:
    """The one-letter flags in an argument such as -it or -shttps://host. Empty for anything else.

    kubectl reads -it as -i -t, and -shttps://host as -s with a value. The
    letters stop at the first flag that takes a value.
    """
    if not arg.startswith("-") or arg.startswith("--"):
        return ""
    found = ""
    for letter in arg[1:]:
        found += letter
        if letter not in _KUBECTL_SWITCH_LETTERS:
            break
    return found


def _kubectl(display: str, argv: list[str]) -> Command:
    args = argv[1:]
    letters = "".join(_letters(arg) for arg in args)
    if _has_flag(args, *_KUBECTL_CLUSTER_FLAGS) or "s" in letters:
        raise CommandError("The console always talks to the tutorial's cluster. Leave out flags that choose another one.")
    # What kubectl is asked to do must come first, so that the console can tell what it is.
    words = list(args)
    while words and words[0].startswith("-"):
        if words[0] in _KUBECTL_LEADING_FLAGS and len(words) > 1:
            words = words[2:]
        elif words[0].startswith("--namespace="):
            words = words[1:]
        else:
            raise CommandError(
                f"Put what kubectl should do before {words[0]}, for example: kubectl get pods -n {config.WORKER_NAMESPACE}"
            )
    if words[:1] == ["edit"] or "i" in letters or "t" in letters or _switched_on(args, "--tty", "--stdin"):
        raise CommandError("That needs an interactive terminal. Change the file in the editor and apply it instead.")
    background = (
        words[:3] == ["ate", "proxy", "actor"]
        or words[:1] in (["port-forward"], ["proxy"])
        or "w" in letters
        or _switched_on(args, "--watch", "--watch-only")
        or ("logs" in words and ("f" in letters or _switched_on(args, "--follow")))
    )
    return Command(display, argv, background, listens=_proxy_port(words))


# What `kubectl ate proxy actor` opens on this machine when the command names no port.
_PROXY_DEFAULT_PORT = 8000
# The flags of that command that take a value. Their values are not ports.
_PROXY_VALUE_FLAGS = ("-a", "--atespace", "--address")


def _proxy_port(words: list[str]) -> int:
    """The port on this machine that `kubectl ate proxy actor` opens. 0 when it is not that command, or cannot be told.

    The command reads its ports as kubectl ate does: none means 8000, one
    number means that port, and LOCAL:REMOTE means LOCAL. With several, the
    first counts.
    """
    if words[:3] != ["ate", "proxy", "actor"]:
        return 0
    plain, skip = [], False
    for word in words[3:]:
        if skip:
            skip = False
        elif word in _PROXY_VALUE_FLAGS:
            skip = True
        elif not word.startswith("-"):
            plain.append(word)
    ports = plain[1:]  # after the actor's name
    if not ports:
        return _PROXY_DEFAULT_PORT
    local = ports[0].partition(":")[0]
    # A port kubectl ate will refuse is not waited for.
    return int(local) if local.isdigit() and 1 <= int(local) <= 65535 else 0


def _docker(display: str, argv: list[str]) -> Command:
    if len(argv) < 2 or argv[1] not in _DOCKER_SUBCOMMANDS:
        allowed = ", ".join(sorted(_DOCKER_SUBCOMMANDS))
        raise CommandError(f"Only these docker commands are available here: {allowed}.")
    return Command(display, argv)


def _local_url(arg: str) -> bool:
    """True for an http(s) URL on this machine, with or without the scheme."""
    try:
        parts = urlsplit(arg if "://" in arg else f"http://{arg}")
        port = parts.port  # raises ValueError for a malformed port
    except ValueError:
        return False
    del port
    return parts.scheme in ("http", "https") and parts.hostname in _LOCAL_HOSTS and parts.username is None


def _curl(display: str, argv: list[str]) -> Command:
    """Allows requests to this machine only, with a short list of options."""
    urls = 0
    args = iter(argv[1:])
    for arg in args:
        name, has_value, attached = arg.partition("=") if arg.startswith("--") else (arg, "", "")
        if name in _CURL_VALUE_OPTIONS:
            # --data= is an empty value, as curl reads it. The next argument is then an argument of its own.
            value = attached if has_value else next(args, None)
            if value is None:
                raise CommandError(f"curl {name} needs a value.")
            if value.startswith("@") and name not in ("-X", "--request", "-m", "--max-time"):
                raise CommandError("Reading a value from a file with @ is not available here. Put it in quotes instead.")
        elif arg in _CURL_FLAGS:
            continue
        elif arg.startswith("-"):
            raise CommandError(f"curl {arg} is not available here.")
        elif _local_url(arg):
            urls += 1
        else:
            raise CommandError("curl can only reach localhost here, where your agent and the actor proxy listen.")
    if not urls:
        raise CommandError("Give curl a localhost URL, for example http://localhost:8000/.")
    # A time limit keeps a request to a stopped proxy from hanging the console.
    return Command(display, ["curl", "--silent", "--show-error", "--max-time", "120", *argv[1:]])


def _python(display: str, argv: list[str]) -> Command:
    if argv[1:] == ["frontdoor.py"]:
        # The learner's front door. It runs kubectl itself, with the environment every console command gets.
        port = config.FRONT_DOOR_PORT
        return Command(
            display, [sys.executable, "-u", "frontdoor.py"], background=True, env={"PORT": str(port)}, port=port, listens=port
        )
    if argv[1:] != ["agent.py"]:
        raise CommandError(
            "Only python3 agent.py and python3 frontdoor.py are available here. They run your programs on this machine."
        )
    settings = config.Settings.load()
    port = config.local_agent_port(settings)
    env = {"PORT": str(port), "HOST": "127.0.0.1"}
    if "SSL_CERT_FILE" not in os.environ:
        # Some Python installs ship without root certificates, which breaks the HTTPS call to the model.
        try:
            import certifi

            env["SSL_CERT_FILE"] = certifi.where()
        except ImportError:
            pass
    # Off the cluster there is no gateway to add the credential, so pass it in.
    access = modelaccess.resolve(settings)
    try:
        env[access.credential_env] = modelaccess.credential(access)
    except modelaccess.ModelAccessError:
        pass  # not configured yet; the agent then sends its placeholder
    return Command(display, [sys.executable, "-u", "agent.py"], background=True, env=env, port=port, listens=port)


def port_in_use(port: int) -> bool:
    """Whether another program on this machine already listens on the port."""
    if not 1 <= port <= 65535:
        return False  # not a port at all, so nothing listens on it
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as err:
            # Only "address in use" means a listener. A port this user may not open, such as
            # one below 1024, fails too, and says nothing about who listens there.
            return err.errno == errno.EADDRINUSE
    return False


def _read_only(display: str, argv: list[str]) -> Command:
    for arg in argv[1:]:
        if arg.startswith("-"):
            continue
        try:
            workspace.path_for(arg)  # raises for anything outside the workspace
        except workspace.WorkspaceError as err:
            raise CommandError(f"{argv[0]} only reads your own files here: {err}.") from err
    return Command(display, argv)


class Job:
    """One running or finished command and its output."""

    _ids = itertools.count(1)

    def __init__(self, command: Command):
        self.id = str(next(Job._ids))
        self.command = command
        self.started = time.time()
        self.ended: float | None = None
        self.exit_code: int | None = None
        self._chunks: list[str] = []
        self._dropped = 0
        self._size = 0
        # Every character the command has printed, also the ones no longer kept.
        self._printed = 0
        self._changed = asyncio.Condition()
        self._process: asyncio.subprocess.Process | None = None
        self._pump_task: asyncio.Task | None = None
        # Called once when the command has ended, before anyone waiting for it is told.
        self.on_end = None

    @property
    def running(self) -> bool:
        return self.exit_code is None

    @property
    def output(self) -> str:
        return "".join(self._chunks)

    def output_after(self, position: int) -> tuple[str, int]:
        """What the command printed after `position`, and the position to ask from next time.

        A position counts characters from the command's start. The page uses it
        to show what a background program printed since it last looked.
        """
        kept = self.output
        first_kept = self._printed - len(kept)
        return kept[max(position - first_kept, 0) :], self._printed

    def summary(self) -> dict:
        return {
            "id": self.id,
            "command": self.command.display,
            "background": self.command.background,
            "running": self.running,
            "exit_code": self.exit_code,
            "started": self.started,
            # How much it has printed so far, as a position for output_after.
            "printed": self._printed,
        }

    async def start(self, cwd: str) -> None:
        self._process = await asyncio.create_subprocess_exec(
            *self.command.argv,
            cwd=cwd,
            env=command_env(self.command.env),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        self._pump_task = asyncio.create_task(self._pump())

    async def _append(self, text: str) -> None:
        async with self._changed:
            self._chunks.append(text)
            self._size += len(text)
            self._printed += len(text)
            while self._size > _MAX_OUTPUT_CHARS and len(self._chunks) > 1:
                self._size -= len(self._chunks.pop(0))
                self._dropped += 1
            self._changed.notify_all()

    async def _pump(self) -> None:
        assert self._process and self._process.stdout
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        cleaner = StreamCleaner()
        try:
            while True:
                data = await self._process.stdout.read(4096)
                if not data:
                    break
                text = cleaner.feed(decoder.decode(data))
                if text:
                    await self._append(text)
            # Bytes of a character that was cut off at the end still count as output.
            rest = cleaner.feed(decoder.decode(b"", final=True)) + cleaner.flush()
            if rest:
                await self._append(rest)
        finally:
            # Whatever went wrong while reading, the command is recorded as ended once it has.
            code = await self._process.wait()
            async with self._changed:
                self.exit_code = code
                self.ended = time.time()
                if self.on_end:
                    self.on_end()
                self._changed.notify_all()

    async def stream(self):
        """Yields ("out", text) as output arrives, then ("exit", code)."""
        position = 0
        while True:
            async with self._changed:
                while position >= self._dropped + len(self._chunks) and self.running:
                    await self._changed.wait()
                new = self._chunks[max(position - self._dropped, 0) :]
                position = self._dropped + len(self._chunks)
                finished = not self.running
            for text in new:
                yield "out", text
            if finished:
                yield "exit", self.exit_code
                return

    async def wait(self, timeout: float) -> bool:
        """Waits for the command to finish. Returns False on timeout."""
        async with self._changed:
            try:
                await asyncio.wait_for(self._changed.wait_for(lambda: not self.running), timeout)
            except asyncio.TimeoutError:
                return False
        return True

    async def stop(self) -> None:
        if not self._process or not self.running:
            return
        # A program that tidies up on the way out, such as the learner's front door, gets time to finish.
        for sig, grace in ((signal.SIGTERM, 15.0), (signal.SIGKILL, 3.0)):
            try:
                os.killpg(self._process.pid, sig)
            except ProcessLookupError:
                # It ended on its own a moment ago. Wait until that is recorded, so the caller sees it stopped.
                await self.wait(3.0)
                break
            if await self.wait(grace):
                break


def _jobs_file():
    return config.STATE_DIR / "background-jobs.json"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def reap_orphans() -> int:
    """Stops commands a previous run left behind, for example after a crash.

    A leftover actor proxy would keep its port, and the learner's next proxy
    command would fail with "address already in use". Commands that belong to
    another tutorial that is still running are left alone.
    """
    try:
        record = json.loads(_jobs_file().read_text())
        owner, entries = record["owner"], record["jobs"]
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    if not isinstance(owner, int) or not isinstance(entries, list) or _alive(owner):
        return 0
    stopped = 0
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("pid"), int) or not isinstance(entry.get("marker"), str):
            continue
        # Only signal the process if it is still the command that was recorded. -ww keeps ps
        # from cutting the command line at the terminal's width, which it does on Linux even into a pipe.
        try:
            current = subprocess.run(
                ["ps", "-ww", "-o", "command=", "-p", str(entry["pid"])], capture_output=True, text=True, errors="replace", timeout=10
            ).stdout
        except (OSError, subprocess.TimeoutExpired):
            # Without ps nothing can be verified. Keep the record for the next start.
            return stopped
        if entry["marker"] and entry["marker"] in current:
            try:
                os.killpg(entry["pid"], signal.SIGTERM)
                stopped += 1
            except (ProcessLookupError, PermissionError):
                pass
    _jobs_file().unlink(missing_ok=True)
    return stopped


class JobManager:
    """Starts commands and remembers the recent ones."""

    _MAX_FINISHED = 60

    def __init__(self) -> None:
        self._jobs: list[Job] = []

    def _record(self) -> None:
        """Writes the running commands to disk, for reap_orphans."""
        entries = [
            {"pid": job._process.pid, "marker": " ".join(job.command.argv[1:])}
            for job in self._jobs
            if job.running and job._process
        ]
        config.write_atomic(_jobs_file(), json.dumps({"owner": os.getpid(), "jobs": entries}))

    def _trim(self) -> None:
        """Forgets the oldest finished commands. A running one is never forgotten."""
        finished = [job for job in self._jobs if not job.running]
        for job in finished[: max(0, len(finished) - self._MAX_FINISHED)]:
            self._jobs.remove(job)

    def get(self, job_id: str) -> Job | None:
        return next((job for job in self._jobs if job.id == job_id), None)

    def all(self) -> list[Job]:
        return list(self._jobs)

    def running_background(self) -> list[Job]:
        return [job for job in self._jobs if job.running and job.command.background]

    async def start(self, command: Command) -> Job:
        config.WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        job = Job(command)
        try:
            await job.start(str(config.WORKSPACE_DIR))
        except FileNotFoundError as err:
            raise CommandError(f"{command.argv[0]} is not installed or not on your PATH.") from err
        self._jobs.append(job)
        self._trim()
        # The record names the commands that are running, so it is written again when one ends.
        job.on_end = self._record
        self._record()
        if not command.background:
            asyncio.create_task(self._enforce_timeout(job))
        return job

    async def _enforce_timeout(self, job: Job) -> None:
        if not await job.wait(_FOREGROUND_TIMEOUT_SECONDS):
            await job.stop()

    async def stop_all(self) -> None:
        await asyncio.gather(*(job.stop() for job in self._jobs if job.running))
        _jobs_file().unlink(missing_ok=True)

    def recent(self, count: int = 8, output_chars: int = 3000) -> list[dict]:
        """The latest commands and the tail of their output, for the tutor and checks."""
        recent = []
        for job in list(self._jobs)[-count:]:
            recent.append(
                {
                    "command": job.command.display,
                    "running": job.running,
                    "exit_code": job.exit_code,
                    "output": job.output[-output_chars:],
                }
            )
        return recent
