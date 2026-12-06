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
# The beginning of a color code whose end has not arrived yet.
_ANSI_BEGUN = re.compile(r"\x1b(\[[0-9;?]*)?$")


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

        text = self._pending + text
        # A color code cut in two by the read is kept until its end arrives. Shown as it is, it
        # could sit in the middle of a credential and keep the two halves from being recognized.
        begun = _ANSI_BEGUN.search(text)
        code = text[begun.start() :] if begun else ""
        text = clean(text[: len(text) - len(code)])
        held = 0
        for secret in modelaccess.secrets_to_redact():
            # Hold back a tail that could be the beginning of a credential.
            for length in range(min(len(secret) - 1, len(text)), held, -1):
                if text.endswith(secret[:length]):
                    held = length
                    break
        ready, self._pending = text[: len(text) - held], text[len(text) - held :] + code
        return ready

    def flush(self) -> str:
        ready, self._pending = clean(self._pending), ""
        return ready
