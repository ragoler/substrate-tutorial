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


"""Starts the tutorial: `python -m tutor`, or ./start.sh."""

from __future__ import annotations

import argparse
import secrets
import threading
import webbrowser

import uvicorn

from .app import create_app
from .runner import reap_orphans

DEFAULT_PORT = 8765


def main() -> None:
    parser = argparse.ArgumentParser(description="The interactive Agent Substrate tutorial.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to serve the page on (default {DEFAULT_PORT})")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page in a browser")
    args = parser.parse_args()

    reap_orphans()
    token = secrets.token_urlsafe(24)
    hosts = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    url = f"http://127.0.0.1:{args.port}/?token={token}"
    print(f"\nAgent Substrate Tutorial\n\n  Open: {url}\n\n  Press Ctrl-C to stop.\n", flush=True)
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    # Listen on this machine only: the page can run commands.
    uvicorn.run(create_app(token, hosts), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
