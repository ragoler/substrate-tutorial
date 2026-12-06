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


"""Gemini, through the Gemini API with a key or through Vertex AI."""

from __future__ import annotations

from google import genai
from google.genai import errors, types

from ..environment import redact
from . import Message, TutorError


class GeminiProvider:
    name = "gemini"

    def __init__(self, model: str, api_key: str = "", vertex_project: str = "", vertex_location: str = "global"):
        self.model = model
        self._key = api_key
        if vertex_project:
            self._client = genai.Client(vertexai=True, project=vertex_project, location=vertex_location)
        else:
            # Said outright: the library otherwise follows GOOGLE_GENAI_USE_VERTEXAI in the
            # environment, and would send the key to Vertex AI against what Settings chose.
            self._client = genai.Client(vertexai=False, api_key=api_key)

    def _safe(self, text: str) -> str:
        """An error text without the key. A service can repeat the key it was sent."""
        return redact(text.replace(self._key, "<redacted>") if self._key else text)

    async def generate(self, system: str, messages: list[Message]) -> str:
        contents = [
            types.Content(role="user" if m.role == "user" else "model", parts=[types.Part(text=m.text)])
            for m in messages
        ]
        try:
            response = await self._client.aio.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(system_instruction=system, temperature=0.3, max_output_tokens=2048),
            )
        except errors.APIError as err:
            raise TutorError(self._safe(f"Gemini answered {err.code}: {err.message}")) from err
        except Exception as err:  # network failures surface as various transport errors
            raise TutorError(self._safe(f"Could not reach Gemini: {err}")) from err
        text = (response.text or "").strip()
        if not text:
            raise TutorError("Gemini returned an empty answer.")
        return text
