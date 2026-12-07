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

"""Which steps the learner has passed. Saved to PROGRESS_FILE.

Progress is kept per chapter. A step is named by its key, "chapter/step":

    {"version": 2,
     "chapters": {"<chapter>": {"steps": {"<step>": {"passed": true, "attempts": 2, "passed_at": 1795827965}},
                                "finished_revision": 1}},
     "current": "<chapter>/<step>"}

finished_revision is the chapter's revision at the time the learner passed
its last step. It lets the course map say when a chapter changed afterwards.
"""

from __future__ import annotations

import json
import time
from typing import Callable

from . import config

VERSION = 2


def _empty() -> dict:
    return {"version": VERSION, "chapters": {}, "current": ""}


def _read() -> dict | None:
    """The progress file, if it holds progress in today's form."""
    try:
        data = json.loads(config.PROGRESS_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) and data.get("version") == VERSION else None


def load() -> dict:
    data = _read()
    if data is None:
        # No file, or one this version cannot read. migrate() converts a file from before chapters existed.
        return _empty()
    # A file edited by hand may hold anything. Keep what has the right shape.
    chapters = data.get("chapters")
    data["chapters"] = {
        chapter_id: {**recorded, "steps": _steps(recorded.get("steps"))}
        for chapter_id, recorded in (chapters if isinstance(chapters, dict) else {}).items()
        if isinstance(recorded, dict)
    }
    data["current"] = data["current"] if isinstance(data.get("current"), str) else ""
    return data


def _steps(recorded: object) -> dict:
    """The steps of one chapter as recorded, without the entries that have the wrong shape."""
    if not isinstance(recorded, dict):
        return {}
    steps = {}
    for step_id, step in recorded.items():
        if isinstance(step, dict):
            attempts = step.get("attempts")
            steps[step_id] = {**step, "passed": step.get("passed") is True, "attempts": attempts if isinstance(attempts, int) else 0}
    return steps


def _save(data: dict) -> None:
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    if config.PROGRESS_FILE.is_file() and _read() is None:
        # About to replace a file this version could not read: keep it, in case it mattered.
        config.PROGRESS_FILE.replace(config.PROGRESS_FILE.with_name("progress-unreadable.json"))
    config.write_atomic(config.PROGRESS_FILE, json.dumps(data, indent=2) + "\n")


def _split(key: str) -> tuple[str, str]:
    chapter_id, _, step_id = key.partition("/")
    return chapter_id, step_id


def entry(data: dict, key: str) -> dict:
    """What is recorded for one step. Empty when the step was never checked."""
    chapter_id, step_id = _split(key)
    return data["chapters"].get(chapter_id, {}).get("steps", {}).get(step_id, {})


def chapter(data: dict, chapter_id: str) -> dict:
    """What is recorded for one chapter."""
    return data["chapters"].get(chapter_id, {})


def record_check(key: str, passed: bool) -> dict:
    data = load()
    chapter_id, step_id = _split(key)
    steps = data["chapters"].setdefault(chapter_id, {"steps": {}}).setdefault("steps", {})
    step = steps.setdefault(step_id, {"passed": False, "attempts": 0})
    step["attempts"] += 1
    if passed and not step["passed"]:
        step["passed"] = True
        step["passed_at"] = int(time.time())
    _save(data)
    return step


def mark_finished(chapter_id: str, revision: int) -> None:
    """Notes the revision of a chapter whose every step the learner has passed."""
    data = load()
    data["chapters"].setdefault(chapter_id, {"steps": {}})["finished_revision"] = revision
    _save(data)


def set_current(key: str) -> None:
    data = load()
    data["current"] = key
    _save(data)


def reset() -> None:
    _save(_empty())


def migrate(key_of_old_id: Callable[[str], str | None]) -> bool:
    """Converts a progress file from before chapters existed. Returns whether it did.

    The old file named steps by their id alone. key_of_old_id maps such an id
    to today's key, or to nothing for a step that no longer exists. The old
    file is kept next to the new one.
    """
    try:
        old = json.loads(config.PROGRESS_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return False
    if not isinstance(old, dict) or old.get("version") == VERSION or not isinstance(old.get("steps"), dict):
        return False
    data = _empty()
    for step_id, recorded in old["steps"].items():
        key = key_of_old_id(step_id)
        if key and isinstance(recorded, dict):
            chapter_id, new_id = _split(key)
            data["chapters"].setdefault(chapter_id, {"steps": {}})["steps"][new_id] = recorded
    data["current"] = key_of_old_id(str(old.get("current", ""))) or ""
    config.write_atomic(config.PROGRESS_FILE.with_name("progress-v1.json"), json.dumps(old, indent=2) + "\n")
    config.write_atomic(config.PROGRESS_FILE, json.dumps(data, indent=2) + "\n")
    return True
