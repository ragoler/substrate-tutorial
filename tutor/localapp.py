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


"""Runs the learner's agent on this machine, so checks can talk to it."""

from __future__ import annotations

import fcntl
import http.client
import json
import os
import random
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from typing import Any

from . import config, workspace
from .environment import command_env, redact

# Requests to this machine go straight there, also when the learner's shell names a proxy for the web.
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LocalAgentError(RuntimeError):
    """The agent did not start. The message carries what it printed."""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def _free_ports(count: int) -> int:
    """Returns the first of `count` neighbouring ports that are all free right now.

    They come from below the range the system hands out by itself, so no
    other program is given one of them a moment later.
    """
    for _ in range(50):
        first = random.randrange(20000, 30000)
        try:
            for port in range(first, first + count):
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", port))
            return first
        except OSError:
            continue
    raise LocalAgentError("Could not find free ports on this machine for the check.")


class LocalAgent:
    """Starts agent.py from the workspace on a free port for the life of a with block.

    The agent gets a data directory of its own, which is gone afterwards, unless
    the caller names one in DATA_DIR. A check never reads or writes the files
    the learner's own runs left in the workspace.
    """

    def __init__(self, env: dict[str, str] | None = None, startup_seconds: float = 8.0):
        self.port = _free_port()
        self._env = env or {}
        self._startup_seconds = startup_seconds
        self._process: subprocess.Popen | None = None
        self._log = tempfile.TemporaryFile(mode="w+")
        self._data = None if "DATA_DIR" in self._env else tempfile.TemporaryDirectory()

    def __enter__(self) -> "LocalAgent":
        try:
            return self._start()
        except BaseException:
            # Nothing calls __exit__ when __enter__ fails.
            self._stop()
            self._cleanup()
            raise

    def _start(self) -> "LocalAgent":
        # No credential of the learner's reaches the agent unless the caller passes one.
        env = command_env()
        if self._data:
            env["DATA_DIR"] = self._data.name
        env.update(self._env)
        env["PORT"] = str(self.port)
        env["HOST"] = "127.0.0.1"
        self._process = subprocess.Popen(
            [sys.executable, "-u", str(workspace.path_for("agent.py"))],
            cwd=config.WORKSPACE_DIR,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=self._log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + self._startup_seconds
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise LocalAgentError(f"agent.py exited right away.\n{self.output()}".strip())
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return self
            except OSError:
                time.sleep(0.1)
        raise LocalAgentError(
            f"agent.py did not start listening on the port in the PORT environment variable.\n{self.output()}".strip()
        )

    def __exit__(self, *exc: object) -> None:
        self._stop()
        self._cleanup()

    def _stop(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()

    def _cleanup(self) -> None:
        self._log.close()
        if self._data:
            self._data.cleanup()

    def output(self) -> str:
        """The last of what the agent printed, with the learner's credentials taken out."""
        self._log.flush()
        self._log.seek(0)
        return redact(self._log.read())[-2000:]

    def request(self, method: str, path: str, body: Any = None, timeout: float = 40) -> tuple[int, Any]:
        """Sends a request. Returns the status and the JSON body, or the text if it is not JSON."""
        return http_request(f"http://127.0.0.1:{self.port}{path}", method, body, timeout)


def http_request(url: str, method: str = "GET", body: Any = None, timeout: float = 40) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with _direct.open(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as err:
        status, raw = err.code, err.read()
    except (urllib.error.URLError, OSError, http.client.HTTPException) as err:
        # Also an answer that is not HTTP, or one that stops halfway: the learner's server may send anything.
        return 0, f"{type(err).__name__}: {err}"
    text = raw.decode(errors="replace")
    try:
        return status, json.loads(text)
    except json.JSONDecodeError:
        return status, text


class ActorProxy:
    """Runs `kubectl ate proxy actor` on a free local port for the life of a with block.

    A request through the proxy resumes a suspended actor, so callers that only
    want to look should check the actor is running first.
    """

    def __init__(self, actor: str, atespace: str = config.ATESPACE):
        self.actor = actor
        self.atespace = atespace
        self.port = _free_port()
        self._process: subprocess.Popen | None = None

    def __enter__(self) -> "ActorProxy":
        self._process = subprocess.Popen(
            ["kubectl", "ate", "proxy", "actor", self.actor, f"{self.port}:80", "-a", self.atespace],
            env=command_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and self._process.poll() is None:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return self
            except OSError:
                time.sleep(0.1)
        self.__exit__()
        raise LocalAgentError(f"Could not open a proxy to actor {self.actor}.")

    def __exit__(self, *exc: object) -> None:
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()

    def request(self, method: str, path: str, body: Any = None, timeout: float = 40) -> tuple[int, Any]:
        return http_request(f"http://127.0.0.1:{self.port}{path}", method, body, timeout)


# What stands in for kubectl when a check runs the learner's front door. It keeps
# its actors in a file, records every call, and its `proxy actor` answers chat
# requests itself, so the door can be tried without a cluster.
_FAKE_KUBECTL = r'''
import fcntl, json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

home = os.environ["FAKE_KUBECTL_DIR"]
state_file = os.path.join(home, "actors.json")
args = sys.argv[1:]
with open(os.path.join(home, "calls.jsonl"), "a") as log:
    log.write(json.dumps(args) + "\n")


class Actors:
    # The actors, read and written under a lock: several copies of this script run at once.
    def __enter__(self):
        self.lock = open(os.path.join(home, "lock"), "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        try:
            with open(state_file) as f:
                self.actors = json.load(f)
        except (FileNotFoundError, ValueError):
            self.actors = {}
        return self.actors

    def __exit__(self, *exc):
        with open(state_file + "." + str(os.getpid()), "w") as f:
            json.dump(self.actors, f)
        os.replace(state_file + "." + str(os.getpid()), state_file)
        self.lock.close()


def fail(message):
    print("Error: " + message, file=sys.stderr)
    sys.exit(1)


if args[:1] != ["ate"]:
    fail("this stand-in only knows kubectl ate")
verb, kind, rest = (args + ["", "", ""])[1], (args + ["", "", ""])[2], args[3:]
name = rest[0] if rest and not rest[0].startswith("-") else ""
# A check asks for a failure through the end of the actor's name.
refused = lambda what: name.endswith("refused" + what)
if (verb, kind) == ("get", "actors"):
    with Actors() as actors:
        print(json.dumps({"actors": [{"metadata": {"name": n}, "status": {"state": s}} for n, s in sorted(actors.items())]}))
elif (verb, kind) == ("get", "actor"):
    with Actors() as actors:
        if name not in actors:
            fail("Actor not found")
    print(name)
elif (verb, kind) == ("create", "actor"):
    with Actors() as actors:
        if name in actors:
            fail("Actor already exists")
        if refused("actor"):
            fail("the stand-in was asked to refuse this actor")
        actors[name] = "ACTOR_STATE_SUSPENDED"
elif (verb, kind) == ("create", "egress-policy"):
    with Actors() as actors:
        if name not in actors:
            fail("actor not found")
    if refused("policy"):
        fail("the stand-in was asked to refuse this policy")
elif (verb, kind) == ("suspend", "actor"):
    if refused("suspend"):
        fail("the stand-in was asked to refuse this suspend")
    with Actors() as actors:
        if name not in actors:
            fail("Actor not found")
        actors[name] = "ACTOR_STATE_SUSPENDED"
elif (verb, kind) == ("delete", "actor"):
    if refused("delete"):
        fail("the stand-in was asked to refuse this delete")
    with Actors() as actors:
        actors.pop(name, None)
elif (verb, kind) == ("proxy", "actor"):
    port = int(rest[1].split(":")[0])

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            with Actors() as actors:
                known = name in actors
                if known:
                    # A request through the proxy wakes the actor.
                    actors[name] = "ACTOR_STATE_RUNNING"
            if not known:
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps({"reply": "a reply from " + name}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
else:
    fail("unknown command: " + " ".join(args))
'''


class FrontDoor:
    """Runs the learner's frontdoor.py against a stand-in for kubectl, for the life of a with block.

    The door makes, wakes, suspends, and deletes actors that exist only in a
    file. `calls` lists the kubectl commands it ran, and `actors` the state
    each stand-in actor is in.
    """

    def __init__(self, actors: dict[str, str] | None = None, idle_seconds: float = 1.0, startup_seconds: float = 8.0):
        self.port = _free_port()
        self._actors = actors or {}
        self._idle_seconds = idle_seconds
        self._startup_seconds = startup_seconds
        self._process: subprocess.Popen | None = None
        self._stopped = False
        # The actors whose proxy was still listening after the door closed by itself.
        self.left_open: list[str] = []
        self._home = tempfile.TemporaryDirectory()
        self._log = tempfile.TemporaryFile(mode="w+")

    def __enter__(self) -> "FrontDoor":
        try:
            return self._start()
        except BaseException:
            # Nothing calls __exit__ when __enter__ fails.
            self.stop()
            self._cleanup()
            raise

    def _start(self) -> "FrontDoor":
        home = self._home.name
        with open(os.path.join(home, "actors.json"), "w") as file:
            json.dump(self._actors, file)
        with open(os.path.join(home, "kubectl.py"), "w") as file:
            file.write(_FAKE_KUBECTL)
        script = os.path.join(home, "kubectl")
        with open(script, "w") as file:
            # A shell wrapper, so a path with a space in it still starts.
            file.write(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(os.path.join(home, 'kubectl.py'))} \"$@\"\n")
        os.chmod(script, 0o755)
        # No credential of the learner's reaches the door.
        env = command_env()
        env.update(
            # The stand-in is the only kubectl the door can find. If it could not
            # start, the door must fail, and never reach the real one and a real cluster.
            PATH=home,
            KUBECONFIG=os.path.join(home, "no-cluster"),
            FAKE_KUBECTL_DIR=home,
            PORT=str(self.port),
            IDLE_SECONDS=str(self._idle_seconds),
            # No real policy to wait for, and the door should look for idle actors often.
            POLICY_SECONDS="0",
            WATCH_SECONDS="0.2",
            # Ports of the check's own: the learner's door may be running, with proxies on the usual ones.
            FIRST_ACTOR_PORT=str(_free_ports(8)),
        )
        try:
            subprocess.run([script, "ate", "get", "actors"], env=env, check=True, capture_output=True, timeout=20)
            os.remove(os.path.join(home, "calls.jsonl"))
        except (OSError, subprocess.SubprocessError) as err:
            raise LocalAgentError(f"The check could not start its stand-in for kubectl: {err}") from err
        self._process = subprocess.Popen(
            [sys.executable, "-u", str(workspace.path_for("frontdoor.py"))],
            cwd=config.WORKSPACE_DIR,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            # A group of its own, so the stand-in proxies it starts are stopped with it.
            start_new_session=True,
        )
        deadline = time.monotonic() + self._startup_seconds
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise LocalAgentError(f"frontdoor.py exited right away.\n{self.output()}".strip())
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return self
            except OSError:
                time.sleep(0.1)
        raise LocalAgentError(
            f"frontdoor.py did not start listening on the port in the PORT environment variable.\n{self.output()}".strip()
        )

    def __exit__(self, *exc: object) -> None:
        self.stop()
        self._cleanup()

    def stop(self, grace: float = 5.0) -> bool:
        """Asks the door to close, with the signal the console's stop button sends. Returns whether it closed by itself.

        Only the door is asked, not the proxies it started, so that what it
        leaves running shows: afterwards `left_open` names the actors whose
        proxy was still there. Then everything the door started is stopped,
        also when the door itself was already gone.
        """
        if not self._process or self._stopped:
            return True
        self._stopped = True
        closed = True
        if self._process.poll() is None:
            try:
                self._process.terminate()
                self._process.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                closed = False
        if closed:
            # A proxy that was told to stop needs a moment to let go of its port.
            deadline = time.monotonic() + 2
            self.left_open = self.open_proxies()
            while self.left_open and time.monotonic() < deadline:
                time.sleep(0.1)
                self.left_open = self.open_proxies()
        try:
            # The door, or anything it left behind. Its group lives on while one member does.
            os.killpg(self._process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        self._process.wait()
        # What was killed is gone a moment later. Nothing a check started outlives the check.
        deadline = time.monotonic() + 2
        while self.open_proxies() and time.monotonic() < deadline:
            time.sleep(0.05)
        return closed

    def _cleanup(self) -> None:
        self._log.close()
        self._home.cleanup()

    def output(self) -> str:
        """The last of what the door printed, with the learner's credentials taken out."""
        self._log.flush()
        self._log.seek(0)
        return redact(self._log.read())[-2000:]

    def _raw_calls(self) -> list[list[str]]:
        try:
            with open(os.path.join(self._home.name, "calls.jsonl")) as file:
                return [json.loads(line) for line in file if line.strip()]
        except FileNotFoundError:
            return []

    def proxy_ports(self, actor: str) -> list[int]:
        """The local ports the door has opened a proxy to this actor on, oldest first."""
        ports = []
        for call in self._raw_calls():
            if call[:4] == ["ate", "proxy", "actor", actor] and len(call) > 4:
                ports.append(int(call[4].split(":")[0]))
        return ports

    def open_proxies(self) -> list[str]:
        """The actors that still have a proxy listening."""
        found = []
        for call in self._raw_calls():
            if call[:3] == ["ate", "proxy", "actor"] and len(call) > 4 and call[3] not in found:
                if any(_listening(port) for port in self.proxy_ports(call[3])):
                    found.append(call[3])
        return found

    @property
    def calls(self) -> list[list[str]]:
        """The `kubectl ate` commands the door ran, without the atespace flag, oldest first."""
        return [[arg for arg in call[1:] if arg not in ("-a", config.ATESPACE)] for call in self._raw_calls()]

    def add_actor(self, name: str, state: str = "ACTOR_STATE_SUSPENDED") -> None:
        """Makes an actor appear behind the door's back, as one made by another program would."""
        # Under the stand-in's own lock, so a command that runs right now does not undo it.
        with open(os.path.join(self._home.name, "lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            current = self.actors
            current[name] = state
            with open(os.path.join(self._home.name, "actors.json.added"), "w") as file:
                json.dump(current, file)
            os.replace(os.path.join(self._home.name, "actors.json.added"), os.path.join(self._home.name, "actors.json"))

    @property
    def actors(self) -> dict[str, str]:
        try:
            with open(os.path.join(self._home.name, "actors.json")) as file:
                return json.load(file)
        except (FileNotFoundError, ValueError):
            return {}

    def request(self, method: str, path: str, body: Any = None, timeout: float = 30) -> tuple[int, Any]:
        return http_request(f"http://127.0.0.1:{self.port}{path}", method, body, timeout)
