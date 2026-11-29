---
title: A volume for the notes
part: Files
summary: Give every actor a directory of its own that Substrate saves with it.
files: [template-v3.yaml]
check: a_volume
hints:
  - "The volume is two lines under `volumes`: `- name: data` and `durableDir: {}`. The mount is `- name: data` with `mountPath: {{DATA_MOUNT}}`. The value of `DATA_DIR` is `{{DATA_MOUNT}}`."
  - "The v3 digest comes from `docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v3`."
  - "A new actor has no egress policy. Give Dave the one you wrote for Carol: `kubectl ate create egress-policy dave -a {{ATESPACE}} -f egress-policy.yaml`."
  - "The check wants Dave running, with a note, after at least one suspend. Suspend him, then send him a message."
---
## Make room first

Substrate never suspends an actor on its own. Alice, Bob, and Carol are
probably still running, and your one worker has room for three actors.
Suspend them:

```console
kubectl ate suspend actor alice -a {{ATESPACE}}
```

```console
kubectl ate suspend actor bob -a {{ATESPACE}}
```

```console
kubectl ate suspend actor carol -a {{ATESPACE}}
```

You can also stop their proxies, with the stop buttons above the console.

## A directory that belongs to the actor

Inside an actor, a file written just anywhere lands on the container's own
file system. That works, but it ties the file to this copy of this image.

A **durable directory** is different. It is a volume that belongs to one
actor. Substrate saves its contents with every snapshot, whatever kind of
snapshot it is, and gives it back when the actor wakes. You declare it in the
template and mount it into the container, the way you did with the trust
bundle.

## Your turn

Build and push version 3 of your image, which has the notes:

```console
docker build --platform {{PLATFORM}} -t {{REGISTRY}}/{{IMAGE_NAME}}:v3 .
```

```console
docker push {{REGISTRY}}/{{IMAGE_NAME}}:v3
```

`template-v3.yaml` is open in the editor. It is Carol's template with a new
name and four blanks. Fill them in:

1. **The image**: the digest name of version 3.

```console
docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v3
```

2. **The volume**: under `volumes`, a volume named `data` of the kind
   `durableDir`. It takes no settings, so you write `durableDir: {}`.

3. **The mount**: mount the volume named `data` at `{{DATA_MOUNT}}`.

4. **The environment variable**: set `DATA_DIR` to `{{DATA_MOUNT}}`, so the
   agent keeps its files there.

Create the template and wait for its golden tag:

```console
kubectl ate create actor-template -f template-v3.yaml
```

```console
kubectl ate get actor-templates -a {{ATESPACE}}
```

## A new user

Create an actor for a fourth user, Dave:

```console
kubectl ate create actor dave -a {{ATESPACE}} --template {{TEMPLATE_V3}}
```

An egress policy belongs to one actor, so Dave has none yet and cannot reach
the model. Give him the policy you wrote for Carol:

```console
kubectl ate create egress-policy dave -a {{ATESPACE}} -f egress-policy.yaml
```

Open a proxy for him on port 8003, give him a note, and ask about it. A new
policy takes a few seconds to apply. If the reply is a model error about a
name, ask again:

```console
kubectl ate proxy actor dave 8003:80 -a {{ATESPACE}}
```

```console
curl -X POST localhost:8003/notes -d '{"note": "My dog is called Rex."}'
```

```console
curl -X POST localhost:8003/chat -d '{"message": "What is my dog called?"}'
```

Suspend him and ask again:

```console
kubectl ate suspend actor dave -a {{ATESPACE}}
```

```console
curl localhost:8003/notes
```

The note came back with him. So did the conversation, because this template
still saves memory. The next steps show what the volume buys you when memory
is not there to help.

Press **Check my work**.
