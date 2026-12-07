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
    target = html.escape(url, quote=True)
    config.write_atomic(
        page,
        f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={target}">'
        f'<title>Agent Substrate Tutorial</title><p><a href="{target}">Open the tutorial</a></p>\n',
        private=True,
    )
    webbrowser.open(page.as_uri())


def main() -> None:
    parser = argparse.ArgumentParser(description="The interactive Agent Substrate tutorial.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to serve the page on (default {DEFAULT_PORT})")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page in a browser")
    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        # Port 0 would let the system choose one, and the page is only served under the port it was told.
        sys.exit("Choose a port between 1 and 65535 with --port.")
    config.load_env_file()
    # The state directory holds credentials and the session link: keep it to this user.
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(config.STATE_DIR, 0o700)
    if not _port_free(args.port):
        sys.exit(f"Port {args.port} is in use. If the tutorial is already running, use that one, or pick another port with --port.")
    reap_orphans()

    returning = (config.STATE_DIR / "session.json").is_file()
    keys = config.launch_keys()
    token = keys["token"]
    hosts = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    # The token travels in the fragment, which browsers never send to a server or put in a Referer.
    url = f"http://127.0.0.1:{args.port}/#token={token}"
    print(f"\nAgent Substrate Tutorial\n\n  Open: {url}\n\n  Press Ctrl-C to stop.\n", flush=True)
    app = create_app(token, hosts, session=keys["session"], instance=keys["instance"])

    def open_unless_already_open() -> None:
        # A page left open from an earlier run asks for news every few seconds, and works again as it is.
        if app.state.page_seen:
            print("  The page you already have open works again. No need to open the link.\n", flush=True)
        else:
            _open_in_browser(url)

    opener = None
    if not args.no_browser:
        # Only a tutorial that ran before can have a page open: give that page time to call.
        opener = threading.Timer(6.0 if returning else 1.0, open_unless_already_open)
        # A tutorial that stops before the timer fires must not wait for it, or open a page to nothing.
        opener.daemon = True
        opener.start()
    try:
        # Listen on this machine only: the page can run commands.
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=args.port,
            log_level="warning",
            # Do not wait forever for an open console stream on Ctrl-C; background commands are stopped on exit.
            timeout_graceful_shutdown=3,
        )
    finally:
        if opener:
            opener.cancel()


if __name__ == "__main__":
    main()
