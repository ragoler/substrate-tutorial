---
title: Give it a memory
part: Basics
summary: Keep the conversation in memory, and see what a restart does to it.
files: [agent.py]
check: give_it_a_memory
needs_cluster: false
hints:
  - "Create the list once, at module level: `history = []`. Appending to it inside a method needs no `global` statement."
  - "In `do_POST`, after you have the reply, append two dicts: `{\"role\": \"user\", \"text\": message}` and `{\"role\": \"agent\", \"text\": reply}`."
  - "Add a `do_GET` method. For the path `/history`, answer `self.send_json(200, {\"history\": history})`. For anything else, answer 404."
---
## A conversation needs memory

A chat agent that forgets every message is not much of an agent. Yours will
keep the conversation in the simplest place there is: a Python list in the
program's memory. No file, no database.

## Your turn

Change `agent.py` so that:

- A module-level list named `history` holds the conversation.
- Every chat adds two entries to it, in this order: the user's message, then
  the agent's reply. Each entry is a dict such as
  `{"role": "user", "text": "hello"}` or `{"role": "agent", "text": "..."}`.
- A `GET` to `/history` answers with status 200 and `{"history": [...]}`.
  A `GET` to any other path answers with 404.

To make the memory visible in the replies, you can also have `think()`
mention how many messages it has seen, for example with
`len(history) // 2 + 1`.

## Try it, then break it

Stop the old copy of your agent if it is still running, then start the new
one and talk to it twice:

```console
python3 agent.py
```

```console
curl -X POST localhost:{{LOCAL_AGENT_PORT}}/chat -d '{"message": "remember me"}'
```

```console
curl localhost:{{LOCAL_AGENT_PORT}}/history
```

Now stop the agent, start it again, and ask for the history once more. It is
empty. The conversation lived in the process, and the process is gone.

This is the problem in its smallest form. To keep the memory you would have
to keep the process running forever, for every user, whether or not they are
talking. Substrate's answer is to save the whole process and bring it back
on demand. You will see that happen to this exact program in a few steps.

Leave the history in memory. Do not write it to a file. Then press
**Check my work**.
