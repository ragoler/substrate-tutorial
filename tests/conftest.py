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

import pytest

from tutor import config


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
        "KUBECONFIG": state / "kubeconfig",
        "BIN_DIR": state / "bin",
    }.items():
        monkeypatch.setattr(config, name, value)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    return tmp_path
