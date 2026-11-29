---
title: What you learned
part: Wrap-up
summary: A summary of the chapter, what the door does, and where to go next.
needs_cluster: false
---
## You finished the chapter

A program of yours now runs the agents:

- it creates an actor the first time a user sends a message, as a copy of a
  briefed agent,
- it suspends the actors nobody is talking to, so one worker serves more
  users than it has room for at once,
- and it puts every actor back when it stops, and deletes a user who leaves.

## The ideas

- **The caller owns the lifecycle.** Substrate wakes an actor when a request
  arrives. It never suspends one on its own. Whoever sends the requests
  decides when an actor is idle.
- **A request wakes a suspended actor.** A user whose actor was suspended
  only sees a slightly slower answer.
- **A worker has to fit the actors that are busy, not all of them.** That is
  the saving. It only works if idle actors are suspended.
- **When no worker has room, the request waits, then fails.** The router
  holds it for a few seconds in case room appears. That is request parking.
- **A new actor needs its own egress policy,** and a few seconds for it to
  apply.
- **A plain suspend for an actor that will wake again. A suspend with
  `--mode=sync` when nobody will be watching.**

## What the door runs

For a new user:

```console
kubectl ate create actor {{USER_PREFIX}}ada -a {{ATESPACE}} --template {{TEMPLATE_V5}} --tag {{TAG_NAME}}
```

```console
kubectl ate create egress-policy {{USER_PREFIX}}ada -a {{ATESPACE}} -f egress-policy.yaml
```

For a user who has gone quiet, and when the door closes:

```console
kubectl ate suspend actor {{USER_PREFIX}}ada -a {{ATESPACE}}
```

```console
kubectl ate suspend actor {{USER_PREFIX}}ada -a {{ATESPACE}} --mode=sync
```

For a user who leaves:

```console
kubectl ate delete actor {{USER_PREFIX}}ada -a {{ATESPACE}}
```

To see how full the workers are:

```console
kubectl ate get workers
```

## Where to read more

These links go to the documentation for Substrate {{SUBSTRATE_VERSION}}, the
version this course uses.

- [The API guide](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/reference/api-guide.md):
  the control plane's API, which a service calls in place of `kubectl ate`,
  and how a request names the actor it is for.
- [Request parking](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/concepts/request-parking.md):
  what the router does with a request for an actor that has no room yet.
- [always-on-agent](https://github.com/agent-substrate/always-on-agent):
  a larger service built on the same idea, a gateway that stays up in front
  of agents that are suspended when idle.

## What comes next

This is the last chapter of the Build track for now. The course map lists
the chapters that are planned: sizing a pool and watching it work, and
deciding what an agent may reach and who may manage it.

Press **Course map** to go on.

## Before you leave

The door's users have actors on your cluster. They are suspended, and cost
only storage. To remove one, start the door and send a `DELETE` for that
user, as you did for Dora.
