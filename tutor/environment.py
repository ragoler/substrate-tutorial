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


_CREDENTIAL_VARIABLES = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "VERTEX_ACCESS_TOKEN", "TUTOR_API_KEY")


def command_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for kubectl, docker, and the other commands the runner starts."""
    env = os.environ.copy()
    env["PATH"] = f"{config.BIN_DIR}{os.pathsep}{env.get('PATH', '')}"
    # A kubeconfig of the tutorial's own, so the learner's is never modified.
    env["KUBECONFIG"] = str(config.KUBECONFIG)
    env.pop("KUBECTL_CONTEXT", None)
    # Commands get a credential only when the runner passes one on purpose.
    for name in _CREDENTIAL_VARIABLES:
        env.pop(name, None)
    if extra:
        env.update(extra)
    return env


def redact(text: str) -> str:
    """Removes the learner's model credential from text shown in the page or sent to the tutor."""
    from . import modelaccess  # imported here: modelaccess imports config, as this module does

    for secret in modelaccess.secrets_to_redact():
        if secret in text:
            text = text.replace(secret, "<redacted>")
    return text


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def clean(text: str) -> str:
    """Prepares command output for the page: no color codes, no API key."""
    return redact(_ANSI.sub("", text))


class StreamCleaner:
    """Cleans output that arrives in pieces, so a credential split across two pieces is still redacted."""

    def __init__(self) -> None:
        self._pending = ""

    def feed(self, text: str) -> str:
        """Takes the next piece and returns what is safe to show now."""
        from . import modelaccess

        self._pending = clean(self._pending + text)
        held = 0
        for secret in modelaccess.secrets_to_redact():
            # Hold back a tail that could be the beginning of a credential.
            for length in range(min(len(secret) - 1, len(self._pending)), held, -1):
                if self._pending.endswith(secret[:length]):
                    held = length
                    break
        ready, self._pending = self._pending[: len(self._pending) - held], self._pending[len(self._pending) - held :]
        return ready

    def flush(self) -> str:
        ready, self._pending = clean(self._pending), ""
        return ready
