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


"""Any service that implements the OpenAI chat completions API."""

from __future__ import annotations

import httpx

from ..environment import redact
from . import Message, TutorError


class OpenAICompatibleProvider:
    name = "openai-compatible"

    def __init__(self, model: str, base_url: str, api_key: str = ""):
        self.model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = api_key
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def _safe(self, text: str) -> str:
        """An error text without the key. A service can repeat the key it was sent."""
        return redact(text.replace(self._key, "<redacted>") if self._key else text)

    async def generate(self, system: str, messages: list[Message]) -> str:
        payload = {
            "model": self.model,
            "temperature": 0.3,
            "messages": [{"role": "system", "content": system}]
            + [{"role": "user" if m.role == "user" else "assistant", "content": m.text} for m in messages],
        }
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                response = await client.post(self._url, json=payload, headers=self._headers)
        except (httpx.HTTPError, httpx.InvalidURL) as err:  # InvalidURL is not an HTTPError
            raise TutorError(self._safe(f"Could not reach the model service: {err}")) from err
        if response.status_code != 200:
            raise TutorError(self._safe(f"The model service answered {response.status_code}: {response.text[:300]}"))
        try:
            text = response.json()["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as err:
            raise TutorError("The model service returned an answer in an unexpected shape.") from err
        if not text:
            raise TutorError("The model service returned an empty answer.")
        return text
