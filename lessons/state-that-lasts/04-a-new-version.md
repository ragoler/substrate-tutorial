---
title: A new version, the same data
part: Versions
summary: Move a living actor to a new version of your agent, and see what comes with it.
files: [template-v4.yaml]
check: a_new_version
hints:
  - "Build and push with the tag `v4`, then put its digest name in `template-v4.yaml`, together with the name `{{TEMPLATE_V4}}`."
  - "An actor can change template only while it is suspended: `kubectl ate suspend actor dave -a {{ATESPACE}}`, then `kubectl ate update actor dave --template {{TEMPLATE_V4}} -a {{ATESPACE}}`."
  - "The check wants Dave on `{{TEMPLATE_V4}}`, running, with his note, and with at least one message sent since the move."
---
## Templates do not change. Actors can move.

A template cannot be edited. A new version of your agent gets a new
template, and new actors made from it run the new version. But Dave already
exists, and he has data.

Substrate lets you point an existing actor at another template, under two
conditions:

- the actor is **suspended**, and
- the new template declares **the same volumes and mounts** as the old one.

The second condition is what protects the data. The actor keeps its durable
directory, and the new version finds its files where the old one left them.

Its memory is another matter. A memory snapshot is a picture of the old
program, and the new program cannot wake up inside it. After the move the
actor starts the new version from the beginning, with the volume attached.
That is called a cold boot.

## Your turn

Build and push version 4, which keeps the conversation in a file:

```console
docker build --platform {{PLATFORM}} -t {{REGISTRY}}/{{IMAGE_NAME}}:v4 .
```

```console
docker push {{REGISTRY}}/{{IMAGE_NAME}}:v4
```

`template-v4.yaml` is open in the editor. It is the version 3 template with
two blanks: its **name**, `{{TEMPLATE_V4}}`, and the **image**, the digest
name of version 4. Leave the rest as it is, also the last line,
`SNAPSHOT_FIDELITY_MEMORY`. The next step is about that line.

```console
docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v4
```

Create it and wait for its golden tag:

```console
kubectl ate create actor-template -f template-v4.yaml
```

```console
kubectl ate get actor-templates -a {{ATESPACE}}
```

## Move Dave

Suspend Dave, then point him at the new template:

```console
kubectl ate suspend actor dave -a {{ATESPACE}}
```

```console
kubectl ate update actor dave --template {{TEMPLATE_V4}} -a {{ATESPACE}}
```

Look at what he has. If his proxy on port 8003 is no longer running, start
it again first:

```console
curl localhost:8003/state
```

`notes` is 1: the note was on the volume, and it came along. `messages` is 0:
version 3 kept the conversation only in memory, and that memory stayed
behind with the old version. That loss happens once. Version 4 writes every
message to the volume.

Talk to him, so there is a conversation to keep:

```console
curl -X POST localhost:8003/chat -d '{"message": "What is my dog called?"}'
```

## Try what is not allowed

Carol's template has no `data` volume. Try to move Dave there:

```console
kubectl ate suspend actor dave -a {{ATESPACE}}
```

```console
kubectl ate update actor dave --template {{TEMPLATE_V2}} -a {{ATESPACE}}
```

Substrate refuses, because the volumes differ. An actor's volumes are fixed
when it is created. Wake Dave again before you check:

```console
curl localhost:8003/state
```

Press **Check my work**.
