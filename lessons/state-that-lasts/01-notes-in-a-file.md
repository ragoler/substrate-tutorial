---
title: Notes in a file
part: Files
summary: Give the agent a place for what it must not forget, and see it outlive the process.
files: [agent.py]
check: notes_in_a_file
needs_cluster: false
hints:
  - "Paste the block above the line `history = []`. It needs no changes."
  - "In `ask_model()`, the line that starts with `data=` becomes `data=json.dumps({\"contents\": contents, **briefing()}).encode(),`."
  - "`GET /notes` answers `self.send_json(200, {\"notes\": read_notes()})`. `POST /notes` calls `add_note(self.read_json()[\"note\"])` first, then answers the same way."
  - "Put the `/notes` branch of `do_POST` before the line that answers 404 for every path except `/chat`."
---
## Memory is not the only place

This chapter starts from the agent you built in "A real model", and from the
cluster as that chapter left it.

Everything your agent knows lives in one Python list, `history`. Substrate
saves that list with the rest of the process's memory when an actor is
suspended, which is why a conversation survives.

Memory has a limit, though. It belongs to one running copy of one version of
your program. A new version of the program cannot use it, and starts with
empty memory.

Some things should outlive the process. In this chapter they go into files.
You start with notes: short facts a user wants the agent to keep, such as
"My dog is called Rex."

## Your turn

1. Copy this block into `agent.py`, above the line `history = []`. It reads
   and writes a file of notes, one per line, and `briefing()` turns the notes
   into an instruction for the model:

```python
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
```

2. Tell the model about the notes. In `ask_model()`, change the line that
   starts with `data=` so that the request carries the briefing:

```python
        data=json.dumps({"contents": contents, **briefing()}).encode(),
```

3. Give the agent two new requests:

   - A `GET` to `/notes` answers with status 200 and `{"notes": [...]}`.
   - A `POST` to `/notes` with a body like `{"note": "My dog is called Rex."}`
     adds the note, then answers the same way.

## Try it

Run the agent on your machine. Stop any old copy first:

```console
python3 agent.py
```

Give it a note, then ask about it:

```console
curl -X POST localhost:{{LOCAL_AGENT_PORT}}/notes -d '{"note": "My dog is called Rex."}'
```

```console
curl -X POST localhost:{{LOCAL_AGENT_PORT}}/chat -d '{"message": "What is my dog called?"}'
```

Now stop the agent with its stop button above the console, start it again,
and look at both kinds of state:

```console
python3 agent.py
```

```console
curl localhost:{{LOCAL_AGENT_PORT}}/history
```

```console
curl localhost:{{LOCAL_AGENT_PORT}}/notes
```

The conversation is gone, as it was the first time you restarted the agent.
The note is still there. Ask about the dog again and the agent still knows,
because the note reaches the model with every request.

On your machine the notes sit in a folder named `data` next to `agent.py`.
In the next step they get a home on Substrate.

Press **Check my work**.
