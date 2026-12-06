---
title: Keep the conversation
part: Files
summary: Save the conversation in a file too, so a fresh process can pick it up.
files: [agent.py]
check: keep_the_conversation
needs_cluster: false
hints:
  - "The block replaces the line `history = []` and the comment above it."
  - "After the two `history.append(...)` lines in `do_POST`, add `save_history()` and `since_start[\"answered\"] += 1`."
  - "`GET /state` answers with a dict of three numbers: `len(read_notes())`, `len(history)`, and `since_start[\"answered\"]`."
---
## The conversation deserves a file too

The notes now outlive the process. The conversation does not: it is still
only a list in memory. In the next step you will move Dave to a new version
of the agent, and that would cost him his conversation.

So keep the conversation in a file as well. The agent reads it once, when it
starts, and writes it after every message.

You also add one number that deliberately lives in memory only: how many
messages this process has answered since it started. It will show you, in
the last step, whether an actor woke with its memory or started afresh.

## Your turn

1. In `agent.py`, replace the line `history = []` and the comment above it
   with this block:

```python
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


# The conversation so far. It is read from the file when the process starts.
history = load_history()
# What this process has done since it started. This lives in memory only.
since_start = {"answered": 0}
```

2. In `do_POST`, after the two lines that add to `history`, save it and
   count the answer:

```python
        save_history()
        since_start["answered"] += 1
```

3. Add one more request. A `GET` to `/state` answers with status 200 and
   three numbers:

```python
{"notes": len(read_notes()), "messages": len(history), "answered_since_start": since_start["answered"]}
```

## Try it

Start the agent on your machine, after stopping any old copy:

```console
python3 agent.py
```

```console
curl -X POST localhost:{{LOCAL_AGENT_PORT}}/chat -d '{"message": "Remember the number 41."}'
```

```console
curl localhost:{{LOCAL_AGENT_PORT}}/state
```

Stop the agent, start it again, and look at its state:

```console
python3 agent.py
```

```console
curl localhost:{{LOCAL_AGENT_PORT}}/state
```

`messages` kept its value, and `answered_since_start` went back to zero.
Ask which number you gave it, and it knows:

```console
curl -X POST localhost:{{LOCAL_AGENT_PORT}}/chat -d '{"message": "Which number did I ask you to remember?"}'
```

In the first chapter a restart wiped the agent's memory. Not any more.

Press **Check my work**.
