---
title: Know your own name
part: Copies
summary: Let each actor read who it is from a file, before you start making copies.
files: [agent.py, template-v5.yaml]
check: know_your_name
hints:
  - "Paste the block above the line `history = load_history()`. In `do_GET`, the `/state` answer gains one entry: `\"actor\": actor_name()`."
  - "The mount is `- name: actor` with `mountPath: {{ACTOR_INFO_DIR}}`. The item is `- field: ACTOR_METADATA_FIELD_NAME` with `path: {{ACTOR_NAME_FILE}}`."
  - "The v5 digest comes from `docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v5`."
  - "Frank is a new actor, made from `{{TEMPLATE_V5}}`. He needs his own egress policy, and a proxy on port 8005."
---
## Why an actor cannot trust its memory

This chapter starts from the agent and the cluster as "State that lasts"
left them.

In this chapter you start new actors from another actor's snapshot. Such an
actor wakes with the other one's memory and with a copy of its files.
Whatever the first actor knew about itself, the copy now believes too.

So an actor must not learn who it is from its memory, from its volume, or
from an environment variable, which is part of the memory. Substrate offers a
safe place: it writes facts about each actor to files that belong to that
actor alone, and are right every time it wakes. You ask for them in the
template, with a volume, the way you asked for the trust bundle.

## Make room first

Suspend the actors you are not using, so the worker has room:

```console
kubectl ate suspend actor dave -a {{ATESPACE}}
```

```console
kubectl ate suspend actor erin -a {{ATESPACE}}
```

## Your turn

1. Copy this block into `agent.py`, above the line
   `history = load_history()`:

```python
# Substrate writes the actor's own name to this file. The agent must not keep
# the name in memory or in its volume: an actor that starts from another
# actor's snapshot wakes with that actor's memory and files.
ACTOR_NAME_FILE = os.environ.get("ACTOR_NAME_FILE", "")


def actor_name():
    """Returns this actor's name, or "local" when the agent runs outside Substrate."""
    try:
        with open(ACTOR_NAME_FILE) as file:
            return file.read().strip()
    except OSError:
        return "local"
```

2. Add the name to what `GET /state` answers, as `"actor": actor_name()`.

3. Build and push version 5:

```console
docker build --platform {{PLATFORM}} -t {{REGISTRY}}/{{IMAGE_NAME}}:v5 .
```

```console
docker push {{REGISTRY}}/{{IMAGE_NAME}}:v5
```

4. `template-v5.yaml` is open in the editor, with three blanks:

   - **The image**: the digest name of version 5.
   - **The item**: under `actorMetadata`, the field
     `ACTOR_METADATA_FIELD_NAME`, written to the file `{{ACTOR_NAME_FILE}}`.
   - **The mount**: mount the volume named `actor` at `{{ACTOR_INFO_DIR}}`.

```console
docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v5
```

Create the template and wait for its golden tag:

```console
kubectl ate create actor-template -f template-v5.yaml
```

```console
kubectl ate get actor-templates -a {{ATESPACE}}
```

## A new actor

This template has one more volume than Dave's, so Dave cannot move to it.
Create a new actor, Frank, with a policy and a proxy on port 8005:

```console
kubectl ate create actor frank -a {{ATESPACE}} --template {{TEMPLATE_V5}}
```

```console
kubectl ate create egress-policy frank -a {{ATESPACE}} -f egress-policy.yaml
```

```console
kubectl ate proxy actor frank 8005:80 -a {{ATESPACE}}
```

```console
curl localhost:8005/state
```

The answer starts with `"actor": "frank"`. Nobody told the program its name:
it read it from the file.

Press **Check my work**.
