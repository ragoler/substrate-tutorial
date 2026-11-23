---
title: Suspend and resume
part: Basics
summary: Put the actor to sleep and watch its memory come back.
files: []
check: suspend_and_resume
hints:
  - "Send Alice a message before you suspend her, so there is something to remember."
  - "Suspend with `kubectl ate suspend actor alice -a {{ATESPACE}}`. You do not resume her by hand: the next request does it."
  - "The check wants Alice running again, with at least two exchanges in her history: one from before the suspend and one from after."
---
## Put her to sleep

Alice is running and holding a short conversation in memory. Ask her what
she remembers:

```console
curl localhost:8000/history
```

Now suspend her:

```console
kubectl ate suspend actor alice -a {{ATESPACE}}
```

Look at the actor and the worker:

```console
kubectl ate get actor alice -a {{ATESPACE}}
```

```console
kubectl ate get workers
```

Alice is `ACTOR_STATE_SUSPENDED` with no worker, and the worker is back to
zero actors. Her process does not exist anywhere. On your own machine, this
is the moment the conversation was lost.

## Wake her up

Do not resume her by hand. Just talk to her:

```console
curl -X POST localhost:8000/chat -d '{"message": "are you still there?"}'
```

```console
curl localhost:8000/history
```

The whole conversation is there, including what was said before the
suspend. Nothing in `agent.py` saved or loaded it. Substrate saved the
running process, memory and all, and restored the same process.

This is the core of Substrate. An actor only costs worker capacity while it
is doing something. The rest of the time it is a snapshot, and coming back
takes a fraction of a second.

In real use, your own service decides when an actor is idle and suspends
it. Here you do it by hand.

Press **Check my work**.
