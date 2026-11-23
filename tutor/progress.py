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

"""Which steps the learner has passed. Saved to PROGRESS_FILE."""

from __future__ import annotations

import json
import time

from . import config


def load() -> dict:
    try:
        return json.loads(config.PROGRESS_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"steps": {}, "current": ""}


def _save(data: dict) -> None:
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    config.PROGRESS_FILE.write_text(json.dumps(data, indent=2) + "\n")


def record_check(step_id: str, passed: bool) -> dict:
    data = load()
    entry = data["steps"].setdefault(step_id, {"passed": False, "attempts": 0})
    entry["attempts"] += 1
    if passed and not entry["passed"]:
        entry["passed"] = True
        entry["passed_at"] = int(time.time())
    _save(data)
    return entry


def set_current(step_id: str) -> None:
    data = load()
    data["current"] = step_id
    _save(data)


def reset() -> None:
    _save({"steps": {}, "current": ""})
