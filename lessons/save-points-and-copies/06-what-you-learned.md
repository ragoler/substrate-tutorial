---
title: What you learned
part: Wrap-up
summary: A summary of the chapter, the commands worth keeping, and what comes next.
needs_cluster: false
---
## You finished the chapter

You used snapshots for more than sleeping:

- you named a snapshot of a briefed agent, and started a new user from it,
- you went back to a save point after a bad turn,
- and you brought back two actors whose worker went away.

## The ideas

- **A tag is a snapshot with a name.** It belongs to the atespace, and it
  stays when the actor it came from changes or is deleted.
- **An actor can start from a tag.** It wakes as a copy of the tagged actor,
  under the same template, and goes its own way from there.
- **A copy needs its own identity and its own policy.** It reads its name
  from a file that Substrate writes, and it gets its own egress policy.
- **Revert goes back to the last snapshot in storage.** Memory and the
  durable directory both go back. Nothing later survives.
- **A plain suspend is quick. A suspend with `--mode=sync` is a save
  point.** Only the second waits until the snapshot is in storage.
- **A crashed actor waits for you.** It does not wake on a request. You
  revert it, and it comes back at its last save point.

## Commands worth keeping

Make a save point:

```console
kubectl ate suspend actor grace -a {{ATESPACE}} --mode=sync
```

Go back to it, from a bad turn or from a crash:

```console
kubectl ate revert actor grace -a {{ATESPACE}}
```

Name a suspended actor's snapshot, and list the names:

```console
kubectl ate create tag {{TAG_NAME}} -a {{ATESPACE}} --actor frank
```

```console
kubectl ate get tags -a {{ATESPACE}}
```

Start a new actor from a tag:

```console
kubectl ate create actor grace -a {{ATESPACE}} --template {{TEMPLATE_V5}} --tag {{TAG_NAME}}
```

## In a template

The actor's own name, written to a file:

```yaml
containers:
- name: agent
  volumeMounts:
  - name: actor
    mountPath: {{ACTOR_INFO_DIR}}

volumes:
- name: actor
  systemInfo:
    dataSources:
    - actorMetadata:
        items:
        - field: ACTOR_METADATA_FIELD_NAME
          path: {{ACTOR_NAME_FILE}}
```

## Where to read more

These links go to the documentation for Substrate {{SUBSTRATE_VERSION}}, the
version this course uses.

- [The `kubectl ate` reference](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/kubectl-ate.md):
  tags, revert, and publishing a tag so that other atespaces can use it.
- [The API guide](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/api-guide.md):
  how long a snapshot lives, what revert keeps, and the facts an actor can
  read about itself.

## What comes next

You have done every step by hand: create an actor, give it a policy, suspend
it when it is idle. In the next chapter, **A front door for many users**, a
Python program of yours does that for every user who shows up.

Press **Course map** to go on.
