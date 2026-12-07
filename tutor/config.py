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

"""Paths, pinned versions, the names the lessons use, and saved settings."""

from __future__ import annotations

import json
import os
import platform
import re
import secrets
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LESSONS_DIR = REPO_ROOT / "lessons"
STATIC_DIR = Path(__file__).parent / "static"

# Everything the tutorial writes lives in these two directories.
# Made absolute here: commands run in other directories, and are given these paths.
STATE_DIR = Path(os.environ.get("TUTORIAL_STATE_DIR") or REPO_ROOT / ".tutorial").expanduser().resolve()
WORKSPACE_DIR = Path(os.environ.get("TUTORIAL_WORKSPACE_DIR") or REPO_ROOT / "workspace").expanduser().resolve()

SUBSTRATE_DIR = STATE_DIR / "substrate"
BIN_DIR = STATE_DIR / "bin"
KUBECONFIG = STATE_DIR / "kubeconfig"
SETTINGS_FILE = STATE_DIR / "settings.json"
PROGRESS_FILE = STATE_DIR / "progress.json"
# The learner's Gemini API key, kept out of settings.json so it is never sent
# to the page or the tutor model.
GEMINI_KEY_FILE = STATE_DIR / "gemini-api-key"
# A short-lived Vertex AI access token, refreshed whenever a Secret is made from it.
VERTEX_TOKEN_FILE = STATE_DIR / "vertex-access-token"
# The key for an OpenAI-compatible tutor service.
TUTOR_KEY_FILE = STATE_DIR / "tutor-api-key"
ENV_FILE = REPO_ROOT / ".env"

# The Substrate release the lessons are written and tested against.
SUBSTRATE_REPO = "https://github.com/agent-substrate/substrate.git"
SUBSTRATE_VERSION = "v1.0.1"
SUBSTRATE_IMAGE_REPO = "ghcr.io/agent-substrate/substrate"
# The identity `kubectl ate proxy actor` presents to the ingress router.
INGRESS_CLIENT_SPIFFE_ID = "spiffe://cluster.local/ns/ate-system/sa/atenet-client"

KIND_CLUSTER_NAME = "substrate-tutorial"
KIND_REGISTRY = "localhost:5001"

# Model the tutor and the learner's agent use unless configured otherwise.
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_API_HOST = "generativelanguage.googleapis.com"
DEFAULT_GKE_ZONE = "us-west1-c"

# Names the lessons ask the learner to use. Checks look for exactly these.
ATESPACE = "tutorial"
WORKER_NAMESPACE = "tutorial-workers"
SECRET_NAMESPACE = "tutorial-secrets"
SECRET_NAME = "gemini"
SECRET_KEY = "credential"
POOL_NAME = "chat-agents"
POOL_LABEL_KEY = "workload"
POOL_LABEL_VALUE = "chat-agent"
IMAGE_NAME = "chat-agent"
TEMPLATE_V1 = "chat-agent"
TEMPLATE_V2 = "chat-agent-v2"
TEMPLATE_V3 = "chat-agent-v3"
TEMPLATE_V4 = "chat-agent-v4"
# The same agent as version 4, with snapshots that keep only its volume.
TEMPLATE_V4_LEAN = "chat-agent-v4-lean"
TEMPLATE_V5 = "chat-agent-v5"
# The tags the learner gives the versions of their image, in the order they build them.
IMAGE_TAGS = ("v1", "v2", "v3", "v4", "v5")
# Where an actor's durable volume is mounted, and what the agent keeps there.
DATA_MOUNT = "/data"
# Where an actor finds its own name, in a file Substrate writes.
ACTOR_INFO_DIR = "/run/ate/actor"
ACTOR_NAME_FILE = "name"
# The tag the learner gives a briefed agent's snapshot.
TAG_NAME = "briefed"
# The learner's front door: the port it listens on, the first port it uses to
# reach its actors, and what it puts in front of a user's name to name their actor.
FRONT_DOOR_PORT = 8090
FIRST_ACTOR_PORT = 8100
USER_PREFIX = "user-"
TRUST_BUNDLE_DIR = "/run/ate/egress-trust-bundle"
TRUST_BUNDLE_FILE = "trust-bundle.pem"
# Port the learner's agent listens on when it runs on their own machine, unless
# Settings names another. The actor proxies in the lessons take 8000 to 8009.
DEFAULT_LOCAL_AGENT_PORT = 8080
PROXY_PORTS = range(8000, 8010)


@dataclass
class Settings:
    """Choices made during setup. Saved to SETTINGS_FILE."""

    # "kind", "gke", or "existing" once a cluster is ready; empty before setup.
    cluster: str = ""
    # Registry the learner pushes images to, without a trailing slash.
    registry: str = ""
    # Platform images are built for, e.g. "linux/arm64".
    platform: str = ""
    # Worker image for the WorkerPool, pinned by digest.
    worker_image: str = ""
    # GKE details, used by setup and teardown.
    gke_project: str = ""
    gke_location: str = ""
    gke_cluster: str = ""
    # How Gemini is reached: "vertex", "api-key", or empty to follow the environment.
    model_access: str = ""
    vertex_project: str = ""
    vertex_location: str = ""
    # Tutor model: "gemini", "openai-compatible", or "none".
    tutor_provider: str = "gemini"
    tutor_model: str = DEFAULT_GEMINI_MODEL
    # Base URL for the openai-compatible provider.
    tutor_base_url: str = ""
    # Port for `python3 agent.py` on this machine; 0 means DEFAULT_LOCAL_AGENT_PORT.
    agent_port: int = 0

    @classmethod
    def load(cls) -> "Settings":
        try:
            raw = json.loads(SETTINGS_FILE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self) -> None:
        write_atomic(SETTINGS_FILE, json.dumps(asdict(self), indent=2) + "\n")


def write_atomic(path: Path, text: str, private: bool = False) -> None:
    """Replaces a file's content in one step, so a reader never finds half of it.

    The text goes to a new file next to the target, which then takes the
    target's name. A crash in between leaves the old content in place.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        handle = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
        with os.fdopen(handle, "w") as file:
            file.write(text)
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def local_agent_port(settings: Settings | None = None) -> int:
    """The port the learner's agent listens on when it runs on their own machine."""
    settings = settings or Settings.load()
    return settings.agent_port or DEFAULT_LOCAL_AGENT_PORT


def launch_keys() -> dict[str, str]:
    """The keys to this copy of the tutorial, made once and kept in the state directory.

    token is the key in the link start.sh prints, session is what the page
    sends with every call, and instance names this copy to the page. Keeping
    them lets a page that is already open go on working after a restart.
    Deleting the file makes the next start hand out new ones.
    """
    path = STATE_DIR / "session.json"
    try:
        saved = json.loads(path.read_text())
        if all(isinstance(saved.get(name), str) and len(saved[name]) >= 16 for name in ("token", "session", "instance")):
            return {name: saved[name] for name in ("token", "session", "instance")}
    except (FileNotFoundError, json.JSONDecodeError, AttributeError):
        pass
    keys = {"token": secrets.token_urlsafe(24), "session": secrets.token_urlsafe(32), "instance": secrets.token_hex(8)}
    _write_private(path, json.dumps(keys) + "\n")
    return keys


def host_platform() -> str:
    """Returns the container platform matching this machine's CPU."""
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    return f"linux/{arch}"


def gemini_api_key() -> str:
    """Returns the saved Gemini API key, or the one in the environment."""
    try:
        key = GEMINI_KEY_FILE.read_text().strip()
        if key:
            return key
    except FileNotFoundError:
        pass
    return os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")


def _write_private(path: Path, text: str) -> None:
    write_atomic(path, text, private=True)


def tutor_api_key() -> str:
    """The key for an OpenAI-compatible tutor service, saved or from the environment."""
    try:
        key = TUTOR_KEY_FILE.read_text().strip()
        if key:
            return key
    except FileNotFoundError:
        pass
    return os.environ.get("TUTOR_API_KEY", "")


def save_tutor_api_key(key: str) -> None:
    _write_private(TUTOR_KEY_FILE, key.strip())


def save_gemini_api_key(key: str) -> None:
    # No trailing newline: the file is loaded into a Secret as it is, and the
    # gateway sends the Secret's value as an HTTP header.
    _write_private(GEMINI_KEY_FILE, key.strip())


def lesson_variables(settings: Settings, images: dict[str, str] | None = None) -> dict[str, str]:
    """Values substituted for {{NAME}} in lesson text and starter files.

    images maps a tag such as "v1" to the digest name of the learner's pushed
    image, when it is known.
    """
    from . import modelaccess  # imported here: modelaccess imports this module

    registry = settings.registry or KIND_REGISTRY
    images = images or {}
    unknown = f"{registry}/{IMAGE_NAME}@sha256:<the digest of your image>"
    return {
        # IMAGE_V1, IMAGE_V2, and so on: the digest name of each version the learner pushed.
        **{f"IMAGE_{tag.upper()}": images.get(tag) or unknown for tag in IMAGE_TAGS},
        "REGISTRY": registry,
        "PLATFORM": settings.platform or host_platform(),
        "WORKER_IMAGE": settings.worker_image or f"{SUBSTRATE_IMAGE_REPO}/ateworker-gvisor:{SUBSTRATE_VERSION}",
        "SUBSTRATE_VERSION": SUBSTRATE_VERSION,
        "ATESPACE": ATESPACE,
        "WORKER_NAMESPACE": WORKER_NAMESPACE,
        "SECRET_NAMESPACE": SECRET_NAMESPACE,
        "SECRET_NAME": SECRET_NAME,
        "SECRET_KEY": SECRET_KEY,
        "POOL_NAME": POOL_NAME,
        "POOL_LABEL_KEY": POOL_LABEL_KEY,
        "POOL_LABEL_VALUE": POOL_LABEL_VALUE,
        "IMAGE_NAME": IMAGE_NAME,
        "TEMPLATE_V1": TEMPLATE_V1,
        "TEMPLATE_V2": TEMPLATE_V2,
        "TEMPLATE_V3": TEMPLATE_V3,
        "TEMPLATE_V4": TEMPLATE_V4,
        "TEMPLATE_V4_LEAN": TEMPLATE_V4_LEAN,
        "TEMPLATE_V5": TEMPLATE_V5,
        "DATA_MOUNT": DATA_MOUNT,
        "ACTOR_INFO_DIR": ACTOR_INFO_DIR,
        "ACTOR_NAME_FILE": ACTOR_NAME_FILE,
        "TAG_NAME": TAG_NAME,
        "FRONT_DOOR_PORT": str(FRONT_DOOR_PORT),
        "FIRST_ACTOR_PORT": str(FIRST_ACTOR_PORT),
        "USER_PREFIX": USER_PREFIX,
        "TRUST_BUNDLE_DIR": TRUST_BUNDLE_DIR,
        "TRUST_BUNDLE_FILE": TRUST_BUNDLE_FILE,
        "LOCAL_AGENT_PORT": str(local_agent_port(settings)),
        **modelaccess.lesson_variables(modelaccess.resolve(settings), lesson_model(settings)),
    }


def lesson_model(settings: Settings) -> str:
    """The Gemini model the learner's agent calls.

    It follows the tutor's model only while the tutor uses Gemini. The model
    of another service, such as a local one, means nothing to Gemini.
    """
    if settings.tutor_provider == "openai-compatible":
        return DEFAULT_GEMINI_MODEL
    return settings.tutor_model or DEFAULT_GEMINI_MODEL


def load_env_file(path: Path | None = None) -> None:
    """Reads KEY=VALUE lines from .env into the environment.

    The file is written for the tutorial, so it wins over a variable of the
    same name that the shell happens to carry.
    """
    path = path or ENV_FILE
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = re.sub(r"^export\s+", "", name.strip())
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue  # not a variable's name, such as a line that starts with =
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ[name] = value
