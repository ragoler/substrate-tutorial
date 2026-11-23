#!/usr/bin/env bash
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


# Starts the tutorial. Creates a Python virtual environment in .venv on the
# first run and installs the runner's packages into it.

set -o errexit -o nounset -o pipefail

cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "${PYTHON}" >/dev/null; then
  echo "error: ${PYTHON} not found. Install Python 3.10 or later." >&2
  exit 1
fi
if ! "${PYTHON}" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  echo "error: Python 3.10 or later is required, found $("${PYTHON}" --version)." >&2
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "Creating a virtual environment in .venv ..."
  "${PYTHON}" -m venv .venv
fi

# Reinstall only when requirements.txt changed since the last install.
stamp=.venv/requirements.sha
want="$(shasum -a 256 requirements.txt | cut -d' ' -f1)"
if [ ! -f "${stamp}" ] || [ "$(cat "${stamp}")" != "${want}" ]; then
  echo "Installing packages ..."
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt
  echo "${want}" > "${stamp}"
fi

exec .venv/bin/python -m tutor "$@"
