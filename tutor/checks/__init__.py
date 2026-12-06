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


"""Checks decide whether a step is done. They are plain code and never call a model."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Callable

from ..config import Settings
from ..environment import redact


@dataclass
class Result:
    """One thing a check looked at."""

    label: str
    ok: bool
    detail: str = ""


class Results(list):
    """The results of one check, in the order they were tested."""

    def expect(self, label: str, ok: object, detail: str = "") -> bool:
        """Records one expectation. The detail is kept only when it failed."""
        passed = bool(ok)
        self.append(Result(label, passed, "" if passed else detail))
        return passed

    def fail(self, label: str, detail: str) -> None:
        self.append(Result(label, False, detail))

    @property
    def passed(self) -> bool:
        return bool(self) and all(result.ok for result in self)

    def as_dicts(self) -> list[dict]:
        return [asdict(result) for result in self]


Check = Callable[[Settings], Results]
_registry: dict[str, Check] = {}


def check(name: str) -> Callable[[Check], Check]:
    """Registers a check under the name a step's front matter refers to."""

    def register(function: Check) -> Check:
        _registry[name] = function
        return function

    return register


def names() -> set[str]:
    _load()
    return set(_registry)


def run(name: str, settings: Settings) -> Results:
    """Runs a check. A check that breaks is reported as a failed result, not as a server error."""
    _load()
    try:
        results = _registry[name](settings)
    except Exception as err:  # a check met something it did not expect on the cluster or in a file
        results = Results()
        results.fail("The check ran to the end", f"It stopped with {type(err).__name__}: {err}. Check again in a moment.")
    # A detail may quote what a program printed or what the cluster answered. The page and the tutor see it.
    for result in results:
        result.label, result.detail = redact(result.label), redact(result.detail)
    return results


def _load() -> None:
    # Each module registers its checks on import.
    from . import (  # noqa: F401
        a_front_door,
        a_real_model,
        save_points_and_copies,
        state_that_lasts,
        your_first_actor,
    )
