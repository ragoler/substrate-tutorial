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

"""The environment commands run in, and redaction of the learner's API key."""

from __future__ import annotations

import os
import re

from . import config


def command_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for kubectl, docker, and the other commands the runner starts."""
    env = os.environ.copy()
    env["PATH"] = f"{config.BIN_DIR}{os.pathsep}{env.get('PATH', '')}"
    # A kubeconfig of the tutorial's own, so the learner's is never modified.
    env["KUBECONFIG"] = str(config.KUBECONFIG)
    env.pop("KUBECTL_CONTEXT", None)
    if extra:
        env.update(extra)
    return env


def redact(text: str) -> str:
    """Removes the learner's API key from text shown in the page or sent to the tutor."""
    key = config.gemini_api_key()
    if len(key) >= 8 and key in text:
        text = text.replace(key, "<redacted>")
    return text


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def clean(text: str) -> str:
    """Prepares command output for the page: no color codes, no API key."""
    return redact(_ANSI.sub("", text))
