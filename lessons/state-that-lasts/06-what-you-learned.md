---
title: What you learned
part: Wrap-up
summary: A summary of the chapter, the commands worth keeping, and what comes next.
needs_cluster: false
---
## You finished the chapter

Your agent used to keep everything in memory. Now:

- its notes and its conversation live in files, on a volume of its own,
- it survives a cold boot, with nothing but that volume,
- and a living actor moved to a new version of the agent and kept its data.

## The ideas

- **Memory belongs to one run of one version.** A new version of the
  program starts with empty memory. So does an actor whose snapshot kept
  only its volume.
- **A durable directory belongs to the actor.** It is saved with every
  snapshot, whatever the kind, and given back when the actor wakes.
- **A snapshot saves as much as the template asks for.** Volumes only, the
  file system too, or memory as well. More is not always better: a lean
  snapshot is small and survives changes that a memory snapshot does not.
- **An actor can move to another template.** It must be suspended, and the
  volumes must be the same. It keeps its volume and starts the new version
  from the beginning.
- **An egress policy belongs to one actor.** Every new actor needs its own.
- **Nothing suspends on its own.** An actor runs, and holds its share of a
  worker, until someone suspends it.

## Commands worth keeping

Move a suspended actor to another template:

```console
kubectl ate suspend actor dave -a {{ATESPACE}}
```

```console
kubectl ate update actor dave --template {{TEMPLATE_V4}} -a {{ATESPACE}}
```

See which template each actor uses, and which are running:

```console
kubectl ate get actors -a {{ATESPACE}}
```

See how full each worker is:

```console
kubectl ate get workers
```

## In a template

A durable directory, mounted into the container:

```yaml
containers:
- name: agent
  volumeMounts:
  - name: data
    mountPath: {{DATA_MOUNT}}

volumes:
- name: data
  durableDir: {}
```

The kind of snapshot:

```yaml
snapshotConfig:
  preferredFidelity: SNAPSHOT_FIDELITY_VOLUMES
```

## Where to read more

These links go to the documentation for Substrate {{SUBSTRATE_VERSION}}, the
version this course uses.

- [The API guide](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/api-guide.md):
  every field of a template, including volumes and `snapshotConfig`.
- [The glossary](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/glossary.md):
  the exact meaning of each kind of snapshot.
- [The `kubectl ate` reference](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/kubectl-ate.md):
  `update actor` and its rules.

## What comes next

A snapshot is not only a way to sleep. In the next chapter, **Save points
and copies**, you give a snapshot a name, start new users from it, go back to
it after a bad turn, and recover an actor that crashed.

Press **Course map** to go on.
