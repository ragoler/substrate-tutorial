---
title: Tag a conversation
part: Copies
summary: Brief one agent, save it for good, and give the snapshot a name.
files: []
check: tag_a_conversation
hints:
  - "Give Frank the note first. The tag keeps what he knows at the moment you suspend him."
  - "Suspend with `--mode=sync`, then tag: `kubectl ate create tag {{TAG_NAME}} -a {{ATESPACE}} --actor frank`."
  - "The check wants a tag named `{{TAG_NAME}}`, taken from Frank, with its snapshot in storage."
---
## A snapshot with a name

An actor has one snapshot of its own. Every suspend replaces it with a new
one, and deleting the actor deletes it.

A **tag** is a named copy of a snapshot. It belongs to the atespace, not to
the actor, so it stays when the actor moves on or is deleted. A tag is how
you keep a moment: an agent that has been set up, briefed, or warmed up, and
is worth starting from again.

## Brief Frank

Turn Frank into a support agent for a kettle. Give him the facts as a note,
and one message:

```console
curl -X POST localhost:8005/notes -d '{"note": "You are the support assistant for the Acme kettle. It boils one litre in two minutes."}'
```

```console
curl -X POST localhost:8005/chat -d '{"message": "Customers will ask you about the kettle. Reply with OK."}'
```

## Save him for good

A plain suspend returns as soon as the snapshot is saved on the node where
the actor ran. Substrate copies it to storage a few minutes later. That is
fast, and it is enough for an actor that will soon wake again.

For a moment you want to keep, ask Substrate to wait until the snapshot is
in storage:

```console
kubectl ate suspend actor frank -a {{ATESPACE}} --mode=sync
```

## Your turn

Give that snapshot the name `{{TAG_NAME}}`:

```console
kubectl ate create tag {{TAG_NAME}} -a {{ATESPACE}} --actor frank
```

Look at the tags in your atespace:

```console
kubectl ate get tags -a {{ATESPACE}}
```

Yours is the one named `{{TAG_NAME}}`. The others, with long names, are the
golden snapshots of your templates. A golden snapshot is a tag too. Substrate
made those, and it starts every new actor from one.

Press **Check my work**.
