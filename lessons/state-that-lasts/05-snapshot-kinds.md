---
title: What a snapshot keeps
part: Versions
summary: Choose how much of an actor Substrate saves, and see the difference.
files: [template-v4-lean.yaml]
check: snapshot_kinds
hints:
  - "The blanks are the name, `{{TEMPLATE_V4_LEAN}}`, the image, and `preferredFidelity: SNAPSHOT_FIDELITY_VOLUMES`. The image is version 4 again: open `template-v4.yaml` from the menu above the editor and copy its `image` line."
  - "Erin needs her own egress policy and her own proxy, on port 8004."
  - "The check wants Erin running after a suspend, with a conversation on file and a count of answers that started again from zero. Chat with her, suspend her, then send one more message."
---
## Three kinds of snapshot

Every template you have written ends with `SNAPSHOT_FIDELITY_MEMORY`. That
line chooses how much of an actor a suspend saves. There are three choices,
and each one includes the ones above it:

| `preferredFidelity` | What a suspend saves | What waking is like |
|---|---|---|
| `SNAPSHOT_FIDELITY_VOLUMES` | The durable directories | The program starts from the beginning |
| `SNAPSHOT_FIDELITY_ROOTFS` | Those, and files written elsewhere on the container's file system | The program starts from the beginning |
| `SNAPSHOT_FIDELITY_MEMORY` | Those, and the memory of the running program | The program continues where it stopped |

Files in `/tmp` count as memory, not as file system: only a memory snapshot
keeps them.

The setting is a preference. It is the most Substrate will save, and a
memory snapshot can only be woken by a worker that matches the one that
took it. When none does, the actor starts from the beginning instead. That
is the same cold boot you saw when Dave changed version.

An agent that keeps what matters on a volume does not mind. Yours does now,
so you can try the leanest kind.

## Your turn

`template-v4-lean.yaml` is open in the editor. It is the version 4 template
with three blanks: its **name**, `{{TEMPLATE_V4_LEAN}}`, the **image**, which
is the same line as in `template-v4.yaml`, and the **fidelity**,
`SNAPSHOT_FIDELITY_VOLUMES`. Fill them in and create it:

```console
kubectl ate create actor-template -f template-v4-lean.yaml
```

```console
kubectl ate get actor-templates -a {{ATESPACE}}
```

Create an actor from it for a fifth user, Erin, with a policy and a proxy:

```console
kubectl ate create actor erin -a {{ATESPACE}} --template {{TEMPLATE_V4_LEAN}}
```

```console
kubectl ate create egress-policy erin -a {{ATESPACE}} -f egress-policy.yaml
```

```console
kubectl ate proxy actor erin 8004:80 -a {{ATESPACE}}
```

Give her a note and two messages, then look at her state. Her policy takes
a few seconds to apply. If a reply is a model error about a name, send the
message again:

```console
curl -X POST localhost:8004/notes -d '{"note": "I live in Lisbon."}'
```

```console
curl -X POST localhost:8004/chat -d '{"message": "Remember the number 41."}'
```

```console
curl -X POST localhost:8004/chat -d '{"message": "Where do I live?"}'
```

```console
curl localhost:8004/state
```

She has answered two messages since she started.

## Suspend both, and compare

Suspend Erin and look again:

```console
kubectl ate suspend actor erin -a {{ATESPACE}}
```

```console
curl localhost:8004/state
```

Her note and her four messages are there, read back from the volume.
`answered_since_start` is 0: the program started from the beginning. Ask her
for the number, and she has it, from the file.

```console
curl -X POST localhost:8004/chat -d '{"message": "Which number did I ask you to remember?"}'
```

Now do the same to Dave, whose template saves memory:

```console
curl localhost:8003/state
```

```console
kubectl ate suspend actor dave -a {{ATESPACE}}
```

```console
curl localhost:8003/state
```

His count of answers did not move. He woke in the middle of the same run.

## Which one to choose

- **Memory** suits a program with a lot in its head that is slow to rebuild:
  a loaded model, a warm cache, a half-finished task. It wakes exactly where
  it stopped.
- **Volumes** suits a program that keeps what matters in files, as yours now
  does. Its snapshots are small, and they survive a new version of the
  program and a different kind of worker.
- **Root file system** sits between the two, for a program that writes
  files outside its volumes.

Whichever you choose, put what must outlive a new version of the program
on a volume.

Press **Check my work**.
