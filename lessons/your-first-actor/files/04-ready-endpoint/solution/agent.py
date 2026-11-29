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

"""A tiny chat agent. One running copy of this program serves one user."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Substrate delivers requests to port 80, on any network interface. PORT and
# HOST let you run the agent differently on your own machine.
PORT = int(os.environ.get("PORT", "80"))
HOST = os.environ.get("HOST", "0.0.0.0")

# The conversation so far. It lives in this process's memory and nowhere else.
history = []


def think(message):
    """Returns the agent's reply to one message.

    A stand-in for a real model, which arrives later in the course.
    """
    number = len(history) // 2 + 1
    return f"You said: {message}. That is message number {number} from you."


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/readyz":
            # Substrate's wake-up probe. It must not touch the conversation.
            self.send_json(200, {"ready": True})
        elif self.path == "/history":
            self.send_json(200, {"history": history})
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/chat":
            self.send_json(404, {"error": "not found"})
            return
        message = self.read_json()["message"]
        reply = think(message)
        history.append({"role": "user", "text": message})
        history.append({"role": "agent", "text": reply})
        self.send_json(200, {"reply": reply})

    # Helpers. You do not need to change anything below this line. -----------

    def read_json(self):
        """Returns the request body parsed as JSON."""
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")

    def send_json(self, status, body):
        """Sends a JSON response."""
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        # One line per request on standard output, where Substrate collects logs.
        print(f"{self.command} {self.path}", flush=True)


if __name__ == "__main__":
    print(f"chat agent listening on port {PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
