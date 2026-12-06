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

"""The learner's files. Everything lives flat in one directory."""

from __future__ import annotations

import re
from pathlib import Path

from . import config

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_BYTES = 200_000
# A file the page did not write, such as one copied into the folder, is opened up to this size.
MAX_READ_BYTES = 2_000_000


class WorkspaceError(ValueError):
    """A file name or content the workspace refuses."""


def path_for(name: str) -> Path:
    """Returns the path of a workspace file, refusing anything outside it."""
    if not NAME_RE.fullmatch(name) or name in (".", ".."):
        raise WorkspaceError(f"{name!r} is not a valid file name")
    path = config.WORKSPACE_DIR / name
    if path.is_symlink():
        raise WorkspaceError(f"{name} is a link, which the workspace does not follow")
    if path.is_dir():
        raise WorkspaceError(f"{name} is a folder, not a file")
    return path


def list_files() -> list[str]:
    if not config.WORKSPACE_DIR.is_dir():
        return []
    return sorted(
        p.name for p in config.WORKSPACE_DIR.iterdir() if p.is_file() and not p.is_symlink() and NAME_RE.fullmatch(p.name)
    )


def exists(name: str) -> bool:
    return path_for(name).is_file()


def read(name: str) -> str:
    path = path_for(name)
    if not path.is_file():
        raise WorkspaceError(f"{name} does not exist")
    if path.stat().st_size > MAX_READ_BYTES:
        raise WorkspaceError(f"{name} is larger than {MAX_READ_BYTES} bytes, which is too large to open here")
    return path.read_text(errors="replace")


def read_or_empty(name: str) -> str:
    return read(name) if exists(name) else ""


def write(name: str, content: str) -> None:
    if len(content.encode()) > MAX_BYTES:
        raise WorkspaceError(f"{name} is larger than {MAX_BYTES} bytes")
    path = path_for(name)
    config.WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def ensure(name: str, content: str) -> bool:
    """Creates the file with the given content if it is missing."""
    if exists(name):
        return False
    write(name, content)
    return True
