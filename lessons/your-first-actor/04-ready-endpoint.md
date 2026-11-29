---
title: Say when you are ready
part: Basics
summary: Add the endpoint Substrate uses to know your agent can take traffic.
files: [agent.py]
check: ready_endpoint
needs_cluster: false
hints:
  - "This goes in `do_GET`, next to `/history`."
  - "For the path `/readyz`, answer `self.send_json(200, {\"ready\": True})`."
  - "Do not touch `history` in the `/readyz` branch. Probes are not part of the conversation."
---
## How Substrate knows your agent is awake

When a request arrives for a sleeping actor, Substrate restores it and then
forwards the request. There is a short moment in between when the program
exists again but may not be listening yet.

Substrate closes that gap with a **wake-up probe**. After each restore it
sends `GET` requests to a path you choose, as fast as it can, and forwards
the real request only once the answer is status 200. If no 200 arrives in
time, the wake-up fails.

The probe runs only while the actor is waking. It does not poll a running
actor.

## Your turn

Add the endpoint the probe will call:

- A `GET` to `/readyz` answers with status 200. The body can be anything.
  In Python, `{"ready": True}` is a good choice. `send_json` turns it into
  the JSON `{"ready": true}`, so a lowercase `true` is what `curl` shows.
- Probes must not change the conversation. The history stays as it was.

A real program might return 503 from `/readyz` until it has loaded a model
or warmed a cache. Yours is ready as soon as it is listening.

Press **Check my work** when it is done.
