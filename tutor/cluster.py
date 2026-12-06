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


"""Read-only views of the cluster and of local images, for the checks and the tutor."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from typing import Any

from . import config
from .environment import command_env, redact


def run(argv: list[str], timeout: float = 30, input: str | None = None) -> subprocess.CompletedProcess:
    """Runs a command and captures its output. Never raises for a failing command."""
    try:
        # errors="replace": a log may hold bytes that are not text, and that must not stop a check.
        if input is not None:
            return subprocess.run(
                argv, capture_output=True, text=True, errors="replace", timeout=timeout, env=command_env(), input=input
            )
        return subprocess.run(
            argv, capture_output=True, text=True, errors="replace", timeout=timeout, env=command_env(), stdin=subprocess.DEVNULL
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(argv, 127, "", f"{argv[0]}: command not found")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", f"{argv[0]}: timed out after {timeout:.0f}s")


def kubectl(*args: str, timeout: float = 30) -> subprocess.CompletedProcess:
    return run(["kubectl", *args], timeout=timeout)


def kubectl_json(*args: str) -> Any | None:
    result = kubectl(*args, "-o", "json")
    return _parse(result)


def ate(*args: str, timeout: float = 30) -> subprocess.CompletedProcess:
    return run(["kubectl", "ate", *args], timeout=timeout)


def ate_json(*args: str) -> Any | None:
    """Runs a kubectl ate command with -o json. Returns None when it fails."""
    return _parse(ate(*args, "-o", "json"))


def _parse(result: subprocess.CompletedProcess) -> Any | None:
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout or "null")
    except json.JSONDecodeError:
        return None


def reachable() -> tuple[bool, str]:
    """Reports whether the Substrate control plane answers."""
    result = ate("get", "atespaces", timeout=20)
    if result.returncode == 0:
        return True, ""
    return False, error_text(result)


def error_text(result: subprocess.CompletedProcess) -> str:
    """The useful part of a failed command's output."""
    lines = [line for line in (result.stderr or result.stdout).splitlines() if not line.startswith("Warning: no --token-file")]
    return redact("\n".join(lines).strip())[-1500:]


def atespace_exists(name: str) -> bool:
    return ate("get", "atespace", name).returncode == 0


def get_actor(name: str, atespace: str = config.ATESPACE) -> dict | None:
    return ate_json("get", "actor", name, "-a", atespace)


def list_actors(atespace: str = config.ATESPACE) -> list[dict]:
    # The control plane writes an empty list as null.
    return (ate_json("get", "actors", "-a", atespace) or {}).get("actors") or []


def get_template(name: str, atespace: str = config.ATESPACE) -> dict | None:
    return ate_json("get", "actor-template", name, "-a", atespace)


def list_workers() -> list[dict]:
    return (ate_json("get", "workers") or {}).get("workers") or []


def get_egress_policy(actor: str, atespace: str = config.ATESPACE) -> dict | None:
    return ate_json("get", "egress-policy", actor, "-a", atespace)


def get_tag(name: str, atespace: str = config.ATESPACE) -> dict | None:
    return ate_json("get", "tag", name, "-a", atespace)


def actor_events(name: str, atespace: str = config.ATESPACE, since: str = "1h", uid: str = "") -> list[dict]:
    """What the control plane logged about one actor lately, oldest first.

    With a uid, only the actor that has that uid counts. An actor that was
    deleted and made again under the same name is another actor.

    Each event has "time", "operation" (such as "suspend", "resume", or
    "revert"), and "state" (such as "running", "suspended", or "crashed").
    The control plane writes one log record for every change of an actor's
    state. Nothing else keeps a history of an actor.
    """
    result = kubectl(
        "logs", "-n", "ate-system", "-l", "app=ate-api-server", "--all-containers", "--prefix=false",
        # kubectl reads at most five logs at once unless told otherwise. A restart of the control
        # plane leaves more containers than that for a while.
        f"--since={since}", "--tail=-1", "--max-log-requests=20", timeout=60,
    )  # fmt: skip
    events = []
    marker = f'"ate.actor.name":"{name}"'
    for line in result.stdout.splitlines() if result.returncode == 0 else []:
        if marker not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if uid and record.get("ate.actor.uid") != uid:
            continue
        if record.get("ate.atespace") == atespace and record.get("msg") in ("Actor state changed", "Actor crashed"):
            events.append(
                {
                    "time": record.get("time", ""),
                    "operation": record.get("ate.actor.operation.name", ""),
                    "state": record.get("ate.actor.state", ""),
                }
            )
    # Two replicas of the control plane log side by side.
    return sorted(events, key=lambda event: _when(event["time"]))


def _when(stamp: object) -> tuple[datetime, str]:
    """A log record's time, for sorting. Times with and without fractions of a second do not sort as text."""
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")), str(stamp)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc), str(stamp)


def actor_state(actor: dict | None) -> str:
    return ((actor or {}).get("status") or {}).get("state", "")


def actor_has_own_snapshot(actor: dict | None) -> bool:
    """True once the actor has been suspended at least once."""
    snapshots = ((actor or {}).get("status") or {}).get("snapshots") or []
    return any(isinstance(snapshot, dict) and snapshot.get("owner") == "SNAPSHOT_OWNER_ACTOR" for snapshot in snapshots)


# The sandbox's own startup lines, which arrive on the same stream as the program's output.
_SANDBOX_LINE = re.compile(r"^[IWEF]\d{4} \d\d:\d\d:\d\d")


def actor_logs(name: str, atespace: str = config.ATESPACE, lines: int = 40) -> str:
    """The tail of what the actor's program printed. Empty unless it is running."""
    result = ate("logs", "actor", name, "-a", atespace, "--source=containers", timeout=20)
    if result.returncode != 0:
        return ""
    messages = []
    for line in result.stdout.splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            record = None
        # A program can print a line that is JSON and not a log record, such as a number.
        message = record.get("message") if isinstance(record, dict) else line
        if not isinstance(message, str):
            message = line
        if not _SANDBOX_LINE.match(message):
            messages.append(message)
    return redact("\n".join(messages[-lines:]))


# Digest names already seen in the registry. A digest never changes, so a hit stays true
# for as long as the registry is the same one.
_in_registry: set[str] = set()


def forget_pushed_images() -> None:
    """Forgets what the registry was seen to hold. A new cluster can come with a new, empty registry."""
    _in_registry.clear()


def local_image(tag: str, registry: str) -> str | None:
    """The digest name Docker has for the learner's image, whether or not it is pushed."""
    repository = f"{registry}/{config.IMAGE_NAME}"
    result = run(["docker", "inspect", "--format", "{{json .RepoDigests}}", f"{repository}:{tag}"])
    if result.returncode != 0:
        return None
    try:
        digests = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    # Docker prints null for an image that was never pushed.
    digests = digests if isinstance(digests, list) else []
    return next((d for d in digests if isinstance(d, str) and d.startswith(repository + "@sha256:")), None)


def pushed_image(tag: str, registry: str) -> str | None:
    """The digest-pinned reference of the learner's image, once the registry has it.

    Docker can report a digest name right after a build, so the registry is asked too.
    """
    image = local_image(tag, registry)
    if not image:
        return None
    if image not in _in_registry:
        if run(["docker", "buildx", "imagetools", "inspect", image], timeout=60).returncode != 0:
            return None
        _in_registry.add(image)
    return image
