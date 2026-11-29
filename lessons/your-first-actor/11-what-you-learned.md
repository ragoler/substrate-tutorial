---
title: What you learned
part: Wrap-up
summary: A summary of the chapter, the commands worth keeping, and what comes next.
needs_cluster: false
---
## You finished the chapter

You started with an empty cluster. You now have a chat agent in plain
Python, running on Agent Substrate, where:

- every user gets a private copy with its own memory,
- and a copy uses hardware only while it is busy, and wakes in a fraction of
  a second.

## The ideas

- **An actor is an ordinary program.** Any container that speaks HTTP on
  port 80 will do. There is no framework and no SDK.
- **Actors and workers are separate.** A worker is a pre-started sandbox
  host. An actor is one copy of your program, with its state, that runs on a
  worker only while it has something to do.
- **Suspending keeps the memory.** Substrate saves a suspended actor, memory
  included, and restores it when the next request arrives. Your program
  never notices.
- **A template is the recipe.** It names an image by digest, the resources,
  and the wake-up probe. A template cannot be changed. To fix one, you delete
  it and create it again.
- **An atespace groups your work.** An actor is known by its atespace and
  its name together.

## Commands worth keeping

Look around:

```console
kubectl ate get atespaces
```

```console
kubectl ate get workers
```

```console
kubectl ate get actor-templates -a {{ATESPACE}}
```

```console
kubectl ate get actors -a {{ATESPACE}}
```

Create things:

```console
kubectl ate create atespace {{ATESPACE}}
```

```console
kubectl ate create actor-template -f template.yaml
```

```console
kubectl ate create actor alice -a {{ATESPACE}} --template {{TEMPLATE_V1}}
```

Talk to an actor, and read what it printed:

```console
kubectl ate proxy actor alice -a {{ATESPACE}}
```

```console
kubectl ate logs actor alice -a {{ATESPACE}} --source=containers
```

Free its hardware. The next request wakes it:

```console
kubectl ate suspend actor alice -a {{ATESPACE}}
```

## Where to read more

These links go to the documentation for Substrate {{SUBSTRATE_VERSION}}, the
version this course uses.

- [Overview](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/get-started/overview.md)
  and [architecture](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/concepts/architecture.md):
  how the parts you met in the first step fit together.
- [The `kubectl ate` reference](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/kubectl-ate.md):
  every command, including the ones this chapter did not use.
- [The resource model](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/resource-model.md)
  and [glossary](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/glossary.md):
  the exact meaning of actor, template, worker pool, and atespace.

## What comes next

Your agent only repeats what it hears. In the next chapter, **A real
model**, it answers with Gemini. You will watch the call fail, because an
actor has no network access by default, then open one door and keep the
credential out of the agent's reach.

That chapter starts from the files and the cluster as you leave them now. It
needs access to Gemini, which **Settings** sets up.

Press **Course map** to go on.

## Before you leave

Your cluster is still running, and the next chapter uses it. If you want to
stop here instead, and the tutorial created the cluster, press the cluster
button at the top right of this page and choose **Delete this cluster**.
Your files stay in the `workspace` folder either way.
