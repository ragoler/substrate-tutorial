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

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from typing import Any

from . import config, workspace
from .environment import command_env


class LocalAgentError(RuntimeError):
    """The agent did not start. The message carries what it printed."""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LocalAgent:
    """Starts agent.py from the workspace on a free port for the life of a with block."""

    def __init__(self, env: dict[str, str] | None = None, startup_seconds: float = 8.0):
        self.port = _free_port()
        self._env = env or {}
        self._startup_seconds = startup_seconds
        self._process: subprocess.Popen | None = None
        self._log = tempfile.TemporaryFile(mode="w+")

    def __enter__(self) -> "LocalAgent":
        env = os.environ.copy()
        # Keep an inherited key from reaching the agent unless the caller passes one.
        for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "VERTEX_ACCESS_TOKEN"):
            env.pop(name, None)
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
                message = f"agent.py exited right away.\n{self.output()}".strip()
                self._log.close()
                raise LocalAgentError(message)
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return self
            except OSError:
                time.sleep(0.1)
        self._stop()
        message = f"agent.py did not start listening on the port in the PORT environment variable.\n{self.output()}".strip()
        self._log.close()
        raise LocalAgentError(message)

    def __exit__(self, *exc: object) -> None:
        self._stop()
        self._log.close()

    def _stop(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()

    def output(self) -> str:
        self._log.flush()
        self._log.seek(0)
        return self._log.read()[-2000:]

    def request(self, method: str, path: str, body: Any = None, timeout: float = 40) -> tuple[int, Any]:
        """Sends a request. Returns the status and the JSON body, or the text if it is not JSON."""
        return http_request(f"http://127.0.0.1:{self.port}{path}", method, body, timeout)


def http_request(url: str, method: str = "GET", body: Any = None, timeout: float = 40) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as err:
        status, raw = err.code, err.read()
    except (urllib.error.URLError, OSError) as err:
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

    def request(self, method: str, path: str, body: Any = None, timeout: float = 40) -> tuple[int, Any]:
        return http_request(f"http://127.0.0.1:{self.port}{path}", method, body, timeout)
