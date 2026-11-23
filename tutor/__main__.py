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
import html
import os
import secrets
import socket
import sys
import threading
import webbrowser

import uvicorn

from . import config
from .app import create_app
from .runner import reap_orphans

DEFAULT_PORT = 8765


def _port_free(port: int) -> bool:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _open_in_browser(url: str) -> None:
    """Opens the link through a private file, so the token is not on any command line."""
    page = config.STATE_DIR / "open.html"
    page.touch(mode=0o600, exist_ok=True)
    page.chmod(0o600)
    target = html.escape(url, quote=True)
    page.write_text(
        f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={target}">'
        f'<title>Agent Substrate Tutorial</title><p><a href="{target}">Open the tutorial</a></p>\n'
    )
    webbrowser.open(page.as_uri())


def main() -> None:
    parser = argparse.ArgumentParser(description="The interactive Agent Substrate tutorial.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to serve the page on (default {DEFAULT_PORT})")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page in a browser")
    args = parser.parse_args()

    config.load_env_file()
    # The state directory holds credentials and the session link: keep it to this user.
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(config.STATE_DIR, 0o700)
    if not _port_free(args.port):
        sys.exit(f"Port {args.port} is in use. If the tutorial is already running, use that one, or pick another port with --port.")
    reap_orphans()

    token = secrets.token_urlsafe(24)
    hosts = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    # The token travels in the fragment, which browsers never send to a server or put in a Referer.
    url = f"http://127.0.0.1:{args.port}/#token={token}"
    print(f"\nAgent Substrate Tutorial\n\n  Open: {url}\n\n  Press Ctrl-C to stop.\n", flush=True)
    if not args.no_browser:
        threading.Timer(1.0, _open_in_browser, args=(url,)).start()
    # Listen on this machine only: the page can run commands.
    uvicorn.run(
        create_app(token, hosts),
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
        # Do not wait forever for an open console stream on Ctrl-C; background commands are stopped on exit.
        timeout_graceful_shutdown=3,
    )


if __name__ == "__main__":
    main()
