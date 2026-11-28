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


"""How the tutorial reaches Gemini: through Vertex AI with gcloud credentials, or with a Gemini API key.

The choice applies to the tutor and to the agent the learner builds. It comes
from the Settings dialog, or from the environment, which start.sh fills from
the git-ignored .env file.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass

from . import config
from .config import Settings

VERTEX = "vertex"
API_KEY = "api-key"
_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

# The last Vertex access token handed out, kept so it can be redacted from output.
_last_token = ""
_credentials = None


class ModelAccessError(RuntimeError):
    """The credential for the model could not be obtained. The message is shown to the learner."""


@dataclass(frozen=True)
class ModelAccess:
    mode: str
    project: str = ""
    location: str = "global"

    @property
    def host(self) -> str:
        if self.mode == API_KEY:
            return config.GEMINI_API_HOST
        return "aiplatform.googleapis.com" if self.location == "global" else f"{self.location}-aiplatform.googleapis.com"

    @property
    def header(self) -> str:
        """The request header that carries the credential."""
        return "x-goog-api-key" if self.mode == API_KEY else "Authorization"

    @property
    def header_prefix(self) -> str:
        return "" if self.mode == API_KEY else "Bearer "

    @property
    def credential_env(self) -> str:
        """The environment variable the learner's agent reads the credential from, off the cluster."""
        return "GEMINI_API_KEY" if self.mode == API_KEY else "VERTEX_ACCESS_TOKEN"

    @property
    def credential_file(self):
        """The file a Kubernetes Secret is created from."""
        return config.GEMINI_KEY_FILE if self.mode == API_KEY else config.VERTEX_TOKEN_FILE

    def url(self, model: str) -> str:
        if self.mode == API_KEY:
            return f"https://{self.host}/v1beta/models/{model}:generateContent"
        return (
            f"https://{self.host}/v1/projects/{self.project}/locations/{self.location}"
            f"/publishers/google/models/{model}:generateContent"
        )


def _truthy(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def resolve(settings: Settings) -> ModelAccess:
    """Settings win over the environment. With neither, an API key is assumed."""
    mode = settings.model_access
    if mode not in (VERTEX, API_KEY):
        mode = VERTEX if _truthy(os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "")) else API_KEY
    return ModelAccess(
        mode=mode,
        project=settings.vertex_project or os.environ.get("GOOGLE_CLOUD_PROJECT", ""),
        location=settings.vertex_location or os.environ.get("GOOGLE_CLOUD_LOCATION", "") or "global",
    )


def missing(access: ModelAccess) -> str:
    """What is still needed before the model can be reached. Empty when nothing is."""
    if access.mode == API_KEY:
        return "" if config.gemini_api_key() else "Add a Gemini API key in Settings, or switch to Vertex AI there."
    if not access.project:
        return "Set your Google Cloud project in Settings, or as GOOGLE_CLOUD_PROJECT in the .env file."
    return ""


def vertex_token() -> str:
    """Returns a fresh access token from the learner's gcloud application-default credentials."""
    global _credentials, _last_token
    import google.auth
    import google.auth.exceptions
    import google.auth.transport.requests

    try:
        if _credentials is None:
            _credentials, _ = google.auth.default(scopes=_SCOPES)
        _credentials.refresh(google.auth.transport.requests.Request())
    except google.auth.exceptions.GoogleAuthError as err:
        _credentials = None
        raise ModelAccessError(
            f"Could not get Google Cloud credentials: {err}\nRun: gcloud auth application-default login"
        ) from err
    _last_token = _credentials.token
    return _last_token


def credential(access: ModelAccess) -> str:
    """The secret the model's API expects: the API key, or a fresh Vertex access token."""
    if access.mode == API_KEY:
        key = config.gemini_api_key()
        if not key:
            raise ModelAccessError(missing(access))
        return key
    if not access.project:
        raise ModelAccessError(missing(access))
    return vertex_token()


def write_credential_file(access: ModelAccess) -> None:
    """Makes the file a Secret is created from current. For Vertex that means a fresh token."""
    if access.mode == VERTEX:
        config._write_private(config.VERTEX_TOKEN_FILE, credential(access))
        return
    key = credential(access)  # raises when no key is saved or set
    if _read(config.GEMINI_KEY_FILE) != key:
        # The key came from the environment. Put it where the lesson's command reads it.
        config.save_gemini_api_key(key)


# A Vertex access token lasts about an hour. Renewing at this interval leaves a wide margin.
SECRET_RENEWAL_SECONDS = 30 * 60


def renew_secret(settings: Settings) -> str:
    """Puts a fresh Vertex access token into the learner's Secret, in place. Says what it did.

    The Secret is updated, never deleted, so there is no moment without a
    credential. Substrate's credential provider rereads Secrets every few
    seconds. Does nothing for an API key, which does not expire, and nothing
    until the learner has created the Secret.
    """
    from . import cluster  # cluster imports this package's environment helpers

    access = resolve(settings)
    if access.mode != VERTEX or not settings.cluster:
        return "not needed"
    where = ("-n", config.SECRET_NAMESPACE)
    if cluster.kubectl("get", "secret", config.SECRET_NAME, *where, timeout=15).returncode != 0:
        return "no secret yet"
    try:
        write_credential_file(access)
    except ModelAccessError as err:
        return f"failed: {err}"
    source = f"--from-file={config.SECRET_KEY}={config.VERTEX_TOKEN_FILE}"
    manifest = cluster.kubectl("create", "secret", "generic", config.SECRET_NAME, *where, source, "--dry-run=client", "-o", "yaml")
    if manifest.returncode != 0:
        return f"failed: {cluster.error_text(manifest)}"
    applied = cluster.run(["kubectl", "apply", "-f", "-"], input=manifest.stdout)
    return "renewed" if applied.returncode == 0 else f"failed: {cluster.error_text(applied)}"


def secrets_to_redact() -> list[str]:
    """Every form of the credential that must not reach the page or the tutor model."""
    found = []
    for secret in (config.gemini_api_key(), _last_token, _read(config.VERTEX_TOKEN_FILE), config.tutor_api_key()):
        if len(secret) >= 8 and secret not in found:
            found.append(secret)
            found.append(base64.b64encode(secret.encode()).decode())
    return found


def _read(path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def lesson_variables(access: ModelAccess, model: str) -> dict[str, str]:
    """The parts of the model lessons that differ between Vertex AI and an API key."""
    vertex = access.mode == VERTEX
    url = access.url("{MODEL}") if not vertex or access.project else access.url("{MODEL}").replace("/projects//", "/projects/YOUR_PROJECT/")
    return {
        "VERTEX": "1" if vertex else "",
        "API_KEY": "" if vertex else "1",
        "MODEL_SERVICE": "Vertex AI" if vertex else "the Gemini API",
        "MODEL_HOST": access.host,
        "MODEL_URL_FSTRING": url,
        "CREDENTIAL": "access token" if vertex else "API key",
        "CREDENTIAL_ENV": access.credential_env,
        "CREDENTIAL_FILE": os.path.relpath(access.credential_file, config.WORKSPACE_DIR),
        "AUTH_HEADER": access.header,
        "AUTH_HEADER_PY": '"Authorization": f"Bearer {CREDENTIAL}"' if vertex else '"x-goog-api-key": CREDENTIAL',
        "AUTH_PLACEHOLDER": "Bearer placeholder" if vertex else "placeholder",
        "REJECTED_ERROR": "HTTP 401" if vertex else "HTTP 400: API key not valid",
        "GEMINI_MODEL": model,
    }
