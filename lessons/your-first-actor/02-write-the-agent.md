---
title: Write the agent
part: Basics
summary: Write a small web server that answers chat messages.
files: [agent.py]
check: write_the_agent
needs_cluster: false
hints:
  - "`self.path` holds the request path. Compare it with `\"/chat\"`."
  - "`self.read_json()` returns the request body as a dict. The message is under the key `\"message\"`."
  - "Answer with `self.send_json(200, {\"reply\": think(message)})`, and with `self.send_json(404, {\"error\": \"not found\"})` for any other path."
---
## An actor is an ordinary program

Substrate does not ask you to use a framework or an SDK. An actor is any
program in a container that speaks HTTP. The only rule for now is that it
listens on **port 80**, the port Substrate sends requests to by default.

Your agent starts as a tiny web server. `agent.py` is open in the editor. It
already has the plumbing: a server, a helper that reads JSON, and a helper
that sends JSON. It also has `think()`, which produces the agent's reply. For
now `think()` only repeats the message. A real model comes in the next
chapter.

## Your turn

Finish `do_POST` so the agent answers chat messages:

- A `POST` to `/chat` with a body like `{"message": "hello"}` answers with
  status 200 and `{"reply": "..."}`, where the reply comes from `think()`.
- A `POST` to any other path answers with status 404.

The editor saves as you type.

## Try it

Run your agent on your own machine. The console runs it on port
{{LOCAL_AGENT_PORT}} and keeps it running in the background:

```console
python3 agent.py
```

If another program on your machine already uses that port, open
**Settings** and choose another one. The commands in the lessons follow.

Send it a message:

```console
curl -X POST localhost:{{LOCAL_AGENT_PORT}}/chat -d '{"message": "hello"}'
```

While the agent runs, it is listed above the console. What it prints from
then on appears in the console too. If a request fails, the error your agent
printed is there, under the command that caused it.

After you change the code, stop the running agent with the **stop** button
next to it above the console, and start it again.

When it works, press **Check my work**. The check starts its own copy of
your agent, so it does not matter whether yours is running.
