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


"""The tutor model. It explains and guides; the checks decide what passes.

Gemini is the default. Any service that speaks the OpenAI chat completions
API also works, which covers most other providers and local models. With no
model configured the tutorial still works: the learner gets authored hints.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

from .. import config
from ..config import Settings

# Key for the openai-compatible provider. Kept beside the Gemini key file.
OPENAI_KEY_ENV = "TUTOR_API_KEY"


class TutorError(RuntimeError):
    """The model could not be reached or refused. The message is shown to the learner."""


@dataclass
class Message:
    role: str  # "user" or "tutor"
    text: str


class Provider(Protocol):
    name: str
    model: str

    async def generate(self, system: str, messages: list[Message]) -> str: ...


def tutor_key_file():
    return config.STATE_DIR / "tutor-api-key"


def openai_key() -> str:
    try:
        key = tutor_key_file().read_text().strip()
        if key:
            return key
    except FileNotFoundError:
        pass
    return os.environ.get(OPENAI_KEY_ENV, "")


def provider_for(settings: Settings) -> Provider | None:
    """Returns the configured provider, or None when the tutor has no model to use."""
    if settings.tutor_provider == "gemini":
        from .gemini import GeminiProvider

        if settings.tutor_vertex_project:
            return GeminiProvider(settings.tutor_model, vertex_project=settings.tutor_vertex_project, vertex_location=settings.tutor_vertex_location)
        key = config.gemini_api_key()
        return GeminiProvider(settings.tutor_model, api_key=key) if key else None
    if settings.tutor_provider == "openai-compatible":
        from .openai_compat import OpenAICompatibleProvider

        if not settings.tutor_base_url:
            return None
        return OpenAICompatibleProvider(settings.tutor_model, settings.tutor_base_url, openai_key())
    return None


def status(settings: Settings) -> dict:
    """What the page shows about the tutor."""
    provider = provider_for(settings)
    if provider:
        return {"available": True, "provider": provider.name, "model": provider.model}
    if settings.tutor_provider == "none":
        reason = "The AI tutor is turned off. Hints written by the lesson authors are still available."
    elif settings.tutor_provider == "gemini":
        reason = "Add a Gemini API key in Settings to turn on the AI tutor."
    else:
        reason = "Set the base URL of your model service in Settings to turn on the AI tutor."
    return {"available": False, "provider": settings.tutor_provider, "model": settings.tutor_model, "reason": reason}
