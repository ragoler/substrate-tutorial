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


"""Shared test setup: every test gets its own state and workspace directories."""

import socket

import pytest

from tutor import cluster, config, health, modelaccess


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    state = tmp_path / "state"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    for name, value in {
        "STATE_DIR": state,
        "WORKSPACE_DIR": workspace,
        "SETTINGS_FILE": state / "settings.json",
        "PROGRESS_FILE": state / "progress.json",
        "GEMINI_KEY_FILE": state / "gemini-api-key",
        "VERTEX_TOKEN_FILE": state / "vertex-access-token",
        "TUTOR_KEY_FILE": state / "tutor-api-key",
        "SUBSTRATE_DIR": state / "substrate",
        "KUBECONFIG": state / "kubeconfig",
        "BIN_DIR": state / "bin",
    }.items():
        monkeypatch.setattr(config, name, value)
    # A port nothing else on this machine uses, so the tests pass where 8080 is taken.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        monkeypatch.setattr(config, "DEFAULT_LOCAL_AGENT_PORT", probe.getsockname()[1])
    # Tests decide the model access themselves; the developer's environment must not.
    for name in (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "VERTEX_ACCESS_TOKEN",
        "TUTOR_API_KEY",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
    ):
        monkeypatch.delenv(name, raising=False)
    # What one test learned about a cluster or a token must not reach the next.
    health.forget()
    cluster.forget_pushed_images()
    monkeypatch.setattr(modelaccess, "_last_token", "")
    monkeypatch.setattr(modelaccess, "_earlier_tokens", [])
    monkeypatch.setattr(modelaccess, "_credentials", None)
    return tmp_path
