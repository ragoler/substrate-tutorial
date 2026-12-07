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
  echo "error: ${PYTHON} not found. Install Python 3.11 or later." >&2
  exit 1
fi
if ! "${PYTHON}" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo "error: Python 3.11 or later is required, found $("${PYTHON}" --version)." >&2
  exit 1
fi

# A virtual environment whose creation stopped halfway has python and no pip. Start it over.
if [ -e .venv ] && ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
  echo "The virtual environment in .venv is incomplete. Creating it again ..."
  rm -rf .venv
fi
if [ ! -x .venv/bin/python ]; then
  echo "Creating a virtual environment in .venv ..."
  "${PYTHON}" -m venv .venv
fi

# Reinstall only when requirements.txt changed since the last install. Python computes the
# checksum: shasum and sha256sum are each missing on some systems.
stamp=.venv/requirements.sha
want="$("${PYTHON}" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' requirements.txt)"
if [ ! -f "${stamp}" ] || [ "$(cat "${stamp}")" != "${want}" ]; then
  echo "Installing packages ..."
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt
  echo "${want}" > "${stamp}"
fi

exec .venv/bin/python -m tutor "$@"
