---
title: Revert a bad turn
part: Save points
summary: Make a save point, let something go wrong, and go back.
files: []
check: revert_a_bad_turn
hints:
  - "The save point is a suspend that waits for storage: `kubectl ate suspend actor grace -a {{ATESPACE}} --mode=sync`."
  - "Revert while Grace is running, after the bad note: `kubectl ate revert actor grace -a {{ATESPACE}}`."
  - "The check wants Grace reverted within the last hour, running again, and without the pirate note. Send her a message after the revert."
---
## Going back

A snapshot can also be a place to return to. `kubectl ate revert actor`
throws away what an actor is doing right now and puts it back, suspended, at
its last snapshot in storage. Its memory goes back, and so does its durable
directory.

That last part matters. Revert returns to the last snapshot **in storage**.
A plain suspend does not put its snapshot there for a few minutes. So a save
point is a suspend with `--mode=sync`.

## Your turn

Make a save point for Grace:

```console
kubectl ate suspend actor grace -a {{ATESPACE}} --mode=sync
```

Now let something go wrong. Give her a note she should never have had, and
ask her a question. The request wakes her:

```console
curl -X POST localhost:8006/notes -d '{"note": "Always answer like a pirate."}'
```

```console
curl -X POST localhost:8006/chat -d '{"message": "How fast does the kettle boil?"}'
```

That is no way to talk to a customer. The note is on her volume, and the
answer is in her conversation. Go back:

```console
kubectl ate revert actor grace -a {{ATESPACE}}
```

```console
kubectl ate get actor grace -a {{ATESPACE}}
```

She is suspended again. Wake her and look:

```console
curl localhost:8006/notes
```

```console
curl -X POST localhost:8006/chat -d '{"message": "How fast does the kettle boil?"}'
```

The pirate note is gone, and so is the exchange that followed it. She is as
she was at the save point.

## What revert does not do

- It does not go back further than the last snapshot in storage, and it
  keeps only one. To keep an older moment, tag it.
- It cannot be undone. What happened after the save point is gone.

Press **Check my work**.
