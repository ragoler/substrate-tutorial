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
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Substrate delivers requests to port 80, on any network interface. PORT and
# HOST let you run the agent differently on your own machine.
PORT = int(os.environ.get("PORT", "80"))
HOST = os.environ.get("HOST", "0.0.0.0")

MODEL = "{{GEMINI_MODEL}}"
# MODEL_URL can be overridden for tests. Normally it is {{MODEL_SERVICE}}.
MODEL_URL = os.environ.get(
    "MODEL_URL",
    f"{{MODEL_URL_FSTRING}}",
)
# On your own machine the {{CREDENTIAL}} comes from the environment. On Substrate
# there is none in the actor: the egress gateway replaces the placeholder.
CREDENTIAL = os.environ.get("{{CREDENTIAL_ENV}}", "placeholder")

# Where the agent keeps what must outlive this process. On Substrate it is a
# volume. On your own machine it is a folder next to this file.
DATA_DIR = os.environ.get("DATA_DIR", "data")
NOTES_FILE = os.path.join(DATA_DIR, "notes.txt")


def read_notes():
    """Returns the notes on file, oldest first."""
    try:
        with open(NOTES_FILE) as file:
            return [line.rstrip("\n") for line in file if line.strip()]
    except FileNotFoundError:
        return []


def add_note(note):
    """Adds one note to the file."""
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(NOTES_FILE, "a") as file:
        file.write(note.replace("\n", " ") + "\n")


def briefing():
    """What the model is told before the conversation: the notes on file."""
    notes = read_notes()
    if not notes:
        return {}
    text = "Notes the user asked you to keep:\n" + "\n".join(f"- {note}" for note in notes)
    return {"systemInstruction": {"parts": [{"text": text}]}}

HISTORY_FILE = os.path.join(DATA_DIR, "history.json")


def load_history():
    """Returns the conversation on file, or an empty one."""
    try:
        with open(HISTORY_FILE) as file:
            return json.load(file)
    except (FileNotFoundError, ValueError):
        return []


def save_history():
    """Writes the conversation to the file."""
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(HISTORY_FILE, "w") as file:
        json.dump(history, file)


# Substrate writes the actor's own name to this file. The agent must not keep
# the name in memory or in its volume: an actor that starts from another
# actor's snapshot wakes with that actor's memory and files.
ACTOR_NAME_FILE = os.environ.get("ACTOR_NAME_FILE", "")


def actor_name():
    """Returns this actor's name, or "local" when the agent runs outside Substrate."""
    try:
        with open(ACTOR_NAME_FILE) as file:
            return file.read().strip()
    except OSError:
        return "local"


# The conversation so far. It is read from the file when the process starts.
history = load_history()
# What this process has done since it started. This lives in memory only.
since_start = {"answered": 0}


def ask_model(message):
    """Sends the conversation so far and the new message to the model. Returns its reply."""
    # Gemini wants each entry as {"role": ..., "parts": [{"text": ...}]}, and
    # calls the agent's side of the conversation "model".
    contents = [
        {"role": "user" if entry["role"] == "user" else "model", "parts": [{"text": entry["text"]}]}
        for entry in history
    ]
    # Add the new message, unless the history already ends with it.
    if not contents or contents[-1]["role"] != "user":
        contents.append({"role": "user", "parts": [{"text": message}]})
    request = urllib.request.Request(
        MODEL_URL,
        data=json.dumps({"contents": contents, **briefing()}).encode(),
        headers={"Content-Type": "application/json", {{AUTH_HEADER_PY}}},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = json.load(response)
        return body["candidates"][0]["content"]["parts"][0]["text"]
    except urllib.error.HTTPError as err:
        detail = err.read().decode(errors="replace")[:300]
        return f"[model error] HTTP {err.code}: {detail}"
    except Exception as err:
        return f"[model error] {type(err).__name__}: {err}"


def think(message):
    """Returns the agent's reply to one message."""
    return ask_model(message)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/readyz":
            # Substrate's wake-up probe. It must not touch the conversation.
            self.send_json(200, {"ready": True})
        elif self.path == "/history":
            self.send_json(200, {"history": history})
        elif self.path == "/notes":
            self.send_json(200, {"notes": read_notes()})
        elif self.path == "/state":
            state = {"notes": len(read_notes()), "messages": len(history), "answered_since_start": since_start["answered"]}
            self.send_json(200, {"actor": actor_name(), **state})
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/notes":
            add_note(self.read_json()["note"])
            self.send_json(200, {"notes": read_notes()})
            return
        if self.path != "/chat":
            self.send_json(404, {"error": "not found"})
            return
        message = self.read_json()["message"]
        reply = think(message)
        history.append({"role": "user", "text": message})
        history.append({"role": "agent", "text": reply})
        save_history()
        since_start["answered"] += 1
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
