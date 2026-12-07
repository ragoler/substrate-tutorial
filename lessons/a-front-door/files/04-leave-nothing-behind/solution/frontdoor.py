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

"""A front door: one program that gives every user their own agent on Substrate."""

import itertools
import json
import os
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "{{FRONT_DOOR_PORT}}"))
ATESPACE = "{{ATESPACE}}"
# Every user's actor is made from this template, and starts from this tag.
TEMPLATE = "{{TEMPLATE_V5}}"
TAG = "{{TAG_NAME}}"
POLICY_FILE = "egress-policy.yaml"
# A user's actor is named after them, with this in front.
PREFIX = "{{USER_PREFIX}}"
# How long an actor may sit unused before the door suspends it, in seconds.
IDLE_SECONDS = float(os.environ.get("IDLE_SECONDS", "20"))
# How long a new egress policy takes to reach the gateway, in seconds.
POLICY_SECONDS = float(os.environ.get("POLICY_SECONDS", "8"))
# How often the door looks for idle actors, in seconds.
WATCH_SECONDS = float(os.environ.get("WATCH_SECONDS", "5"))
# The first of the local ports the door uses to reach its actors.
FIRST_ACTOR_PORT = int(os.environ.get("FIRST_ACTOR_PORT", "{{FIRST_ACTOR_PORT}}"))

# What the door knows about each user, by the user's name:
#   "actor":     the name of their actor
#   "awake":     whether the actor is running, as far as the door knows
#   "last_used": when the user last sent a message
#   "port":      the local port that leads to the actor, once the door has opened one
#   "proxy":     the process behind that port
#   "ready":     whether the actor is known to exist
#   "setup":     a lock, so two messages do not prepare the same actor at once
users = {}
# Held only while the door adds or removes a user.
lock = threading.Lock()
# The local ports the door gives out, one after another. A port is never given out twice,
# so a new proxy cannot meet an old one that is still on its way out.
ports = itertools.count(FIRST_ACTOR_PORT)


# The kubectl ate commands from the earlier chapters, written as calls to ate().
# Each word of a command is one string. ate() adds "-a" and the atespace itself.
#
#   ate("get", "actor", NAME)                       does not work when there is no such actor
#   ate("create", "actor", NAME,
#       "--template", TEMPLATE, "--tag", TAG)       a new actor that starts from the tag's snapshot
#   ate("create", "egress-policy", NAME,
#       "-f", POLICY_FILE)                          lets the actor reach what the file allows
#   ate("suspend", "actor", NAME)                   returns at once; the snapshot is saved a moment later
#   ate("suspend", "actor", NAME, "--mode=sync")    returns when the snapshot is in storage
#   ate("delete", "actor", NAME)                    deletes the actor, and its egress policy with it
#
# Every call returns two values: whether the command worked, and what it printed.
def ate(*args):
    """Runs one `kubectl ate` command in the course's atespace.

    Returns whether it worked, and what it printed: its output when it
    worked, and its error when it did not.
    """
    result = subprocess.run(["kubectl", "ate", *args, "-a", ATESPACE], capture_output=True, text=True)
    return result.returncode == 0, (result.stdout if result.returncode == 0 else result.stderr).strip()


def ensure_actor(actor):
    """Makes sure the actor exists and may reach the model. Returns whether it does."""
    exists, _ = ate("get", "actor", actor)
    if exists:
        return True
    created, _ = ate("create", "actor", actor, "--template", TEMPLATE, "--tag", TAG)
    if not created:
        return False
    allowed, _ = ate("create", "egress-policy", actor, "-f", POLICY_FILE)
    if not allowed:
        # Do not leave an actor that cannot reach the model. The next try starts clean.
        ate("delete", "actor", actor)
        return False
    # A new policy takes a few seconds to apply. Wait, so the first message does not fail.
    time.sleep(POLICY_SECONDS)
    return True


def suspend_idle():
    """Suspends every actor that is awake and that nobody has used for IDLE_SECONDS."""
    now = time.time()
    for entry in list(users.values()):
        if entry["awake"] and now - entry["last_used"] > IDLE_SECONDS:
            suspended, _ = ate("suspend", "actor", entry["actor"])
            if suspended:
                entry["awake"] = False


def close():
    """Suspends every actor that is awake, and waits until each snapshot is in storage."""
    for entry in list(users.values()):
        if entry["awake"]:
            ate("suspend", "actor", entry["actor"], "--mode=sync")
            entry["awake"] = False


def forget(user):
    """Deletes a user's actor, then forgets the user. Returns whether the actor was deleted."""
    entry = users.get(user)
    if entry is None:
        return False
    deleted, _ = ate("delete", "actor", entry["actor"])
    if not deleted:
        return False
    if entry["proxy"]:
        entry["proxy"].terminate()
    with lock:
        users.pop(user, None)
    return True


# The plumbing. You do not need to change anything below this line. -------------


def new_entry(actor, ready, awake=False):
    return {"actor": actor, "awake": awake, "last_used": time.time(), "port": None, "proxy": None, "ready": ready, "setup": threading.Lock()}


def adopt():
    """Asks Substrate which users already have an actor, so a door that starts again knows them."""
    listed, output = ate("get", "actors", "-o", "json")
    if not listed:
        return
    for actor in json.loads(output or "{}").get("actors", []):
        name = actor.get("metadata", {}).get("name", "")
        if name.startswith(PREFIX):
            awake = actor.get("status", {}).get("state") == "ACTOR_STATE_RUNNING"
            users[name[len(PREFIX):]] = new_entry(name, ready=True, awake=awake)


def open_proxy(actor, port):
    """Starts `kubectl ate proxy actor` on a local port, and waits until the port answers."""
    proxy = subprocess.Popen(
        ["kubectl", "ate", "proxy", "actor", actor, f"{port}:80", "-a", ATESPACE],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 15
    while time.time() < deadline and proxy.poll() is None:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return proxy
        except OSError:
            time.sleep(0.1)
    proxy.terminate()
    return None


def reach(user):
    """Returns what the door knows about a user. On first use it makes their actor and opens a way to it."""
    with lock:
        entry = users.setdefault(user, new_entry(PREFIX + user, ready=False))
    # One user's first message takes a while. The others must not wait for it.
    with entry["setup"]:
        if not entry["ready"]:
            if not ensure_actor(entry["actor"]):
                with lock:
                    if users.get(user) is entry:
                        del users[user]
                return None
            entry["ready"] = True
        if entry["proxy"] is None or entry["proxy"].poll() is not None:
            entry["port"] = next(ports)
            entry["proxy"] = open_proxy(entry["actor"], entry["port"])
            if entry["proxy"] is None:
                return None
    return entry


def chat(user, message):
    """Sends one message to the user's actor. Returns the status and the body of the answer."""
    entry = reach(user)
    if entry is None:
        return 502, {"error": f"The door could not prepare an actor for {user}."}
    entry["last_used"] = time.time()
    request = urllib.request.Request(
        f"http://127.0.0.1:{entry['port']}/chat",
        data=json.dumps({"message": message}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            # A request through the proxy wakes a suspended actor.
            entry["awake"] = True
            entry["last_used"] = time.time()
            return response.status, json.load(response)
    except urllib.error.HTTPError as err:
        # Substrate could not wake the actor, for example because no worker has room.
        return err.code, {"error": err.read().decode(errors="replace").strip()}
    except OSError as err:
        return 502, {"error": str(err)}


def watch():
    """Looks for idle actors every few seconds, for as long as the door is open."""
    while True:
        time.sleep(WATCH_SECONDS)
        suspend_idle()


def stop_proxies():
    for entry in list(users.values()):
        if entry["proxy"]:
            entry["proxy"].terminate()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if not self.path.startswith("/chat/") or not self.path[6:].isalnum():
            self.send_json(404, {"error": "POST to /chat/NAME, with a name made of letters and digits"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        message = json.loads(self.rfile.read(length) or b"{}").get("message", "")
        self.send_json(*chat(self.path[6:].lower(), message))

    def do_GET(self):
        if self.path != "/users":
            self.send_json(404, {"error": "not found"})
            return
        now = time.time()
        listed = [
            {"user": user, "actor": entry["actor"], "awake": entry["awake"], "idle_seconds": round(now - entry["last_used"])}
            for user, entry in sorted(users.items())
            if entry["ready"]
        ]
        self.send_json(200, {"users": listed})

    def do_DELETE(self):
        user = self.path[7:].lower() if self.path.startswith("/users/") else ""
        if user not in users:
            self.send_json(404, {"error": "no such user"})
        elif forget(user):
            self.send_json(200, {"deleted": user})
        else:
            self.send_json(502, {"error": f"The door could not delete the actor of {user}."})

    def send_json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        print(f"{self.command} {self.path}", flush=True)


def stop(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    # Take the port first. If another door has it, this one must not touch any actor.
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    adopt()
    threading.Thread(target=watch, daemon=True).start()
    # The stop button sends SIGTERM. Treat it like Ctrl-C, so the door closes properly.
    signal.signal(signal.SIGTERM, stop)
    print(f"front door listening on port {PORT}, with {len(users)} users known", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        close()
        stop_proxies()
        print("front door closed", flush=True)
