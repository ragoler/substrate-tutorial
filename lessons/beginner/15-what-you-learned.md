---
title: What you learned
part: Wrap-up
summary: A summary of the chapter, the commands worth keeping, and where to go next.
needs_cluster: false
---
## You finished the chapter

You started with an empty cluster. You now have a chat agent in plain
Python, running on Agent Substrate, where:

- every user gets a private copy with its own memory,
- a copy uses hardware only while it is busy, and wakes in a fraction of a
  second,
- it can reach one host on the internet and nothing else,
- and its {{CREDENTIAL}} is added by the gateway, out of the agent's reach.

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
  and the wake-up probe. Templates cannot be changed, so a new image means a
  new template.
- **An atespace groups your work.** An actor is known by its atespace and
  its name together.
- **The network is closed by default.** An egress policy lists the hosts one
  actor may call. Everything else stays blocked.
- **Credentials stay outside the actor.** The egress gateway adds them to
  requests on the way out, so they are never in your code, the image, the
  template, or a snapshot.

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

Control what it may reach:

```console
kubectl ate create egress-policy carol -a {{ATESPACE}} -f egress-policy.yaml
```

```console
kubectl ate get egress-policy carol -a {{ATESPACE}} -o yaml
```

```console
kubectl ate delete egress-policy carol -a {{ATESPACE}}
```

## Where to read more

These links go to the documentation for Substrate {{SUBSTRATE_VERSION}}, the
version this course uses.

- [Overview](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/get-started/overview.md)
  and [architecture](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/concepts/architecture.md):
  how the parts you met in step 1 fit together.
- [The `kubectl ate` reference](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/kubectl-ate.md):
  every command, including the ones this course did not use.
- [The resource model](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/resource-model.md)
  and [glossary](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/glossary.md):
  the exact meaning of actor, template, worker pool, and atespace.
- [Egress traffic](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/egress-traffic.md)
  and [credential injection](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/egress-credential-injection.md):
  the full story behind the last three steps.

## Next steps

- **Make it yours.** Change `think()` or the prompt, build version 3, and
  give it a new template. You know every step.
- **Keep files, not only memory.** Your agent's state lives in process
  memory. The [volumes guide](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/csi-volumes.md)
  shows how an actor gets durable storage.
- **Go back in time.** `kubectl ate revert actor` returns an actor to its
  last saved state, and tags let you start new actors from a snapshot. Both
  are in the `kubectl ate` reference.
- **Decide who may do what.** This course used one shared identity. The
  [authentication](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/authentication.md)
  and [authorization](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/authorization.md)
  guides cover real users and roles.
- **Watch it run.** The [observability guide](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/observability.md)
  covers metrics and logs.
- **See a larger application.** [always-on-agent](https://github.com/agent-substrate/always-on-agent)
  runs messaging agents as suspendable actors, one per conversation, which
  is the design you just built at a larger scale.

## Before you leave

Your cluster is still running. If the tutorial created it, you can remove
it: press the cluster button at the top right of this page and choose
**Delete this cluster**. Your files stay in the `workspace` folder either
way.
