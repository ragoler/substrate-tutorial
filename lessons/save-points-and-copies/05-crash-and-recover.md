---
title: Crash and recover
part: Save points
summary: Take away the worker under two running actors, and bring them back.
files: []
check: crash_and_recover
hints:
  - "Both actors must be running when the worker pod goes: ask each one for `/state` first."
  - "A crashed actor does not wake on a request. Revert it first: `kubectl ate revert actor grace -a {{ATESPACE}}`."
  - "The check wants a crash of Grace within the last hour, and no actor left crashed. Revert Frank too, then send Grace a message."
---
## When the worker goes away

An actor runs on a worker, and a worker is a pod. Pods go away: a node is
replaced, a machine restarts, someone deletes the wrong thing. When that
happens to a worker, every actor running on it at that moment is lost
mid-thought. Substrate marks those actors **crashed**.

A suspended actor loses nothing. It was not on the worker.

Substrate does not repair a crashed actor on its own, because only you know
whether going back to the last save point is acceptable. You decide, with
the command you just learned.

## Your turn

Make sure Frank and Grace are both running:

```console
curl localhost:8005/state
```

```console
curl localhost:8006/state
```

```console
kubectl ate get actors -a {{ATESPACE}}
```

Now take their worker away. Your pool will start a new one in its place:

```console
kubectl delete pod --all -n {{WORKER_NAMESPACE}}
```

```console
kubectl get pods -n {{WORKER_NAMESPACE}}
```

When the new pod is running, look at your actors:

```console
kubectl ate get actors -a {{ATESPACE}}
```

Frank and Grace are `ACTOR_STATE_CRASHED`. The actors that were suspended
are untouched. Try to reach Grace:

```console
curl localhost:8006/state
```

The router answers that she is unavailable, and names the state she is in.
A crashed actor does not wake on a request.

## Bring them back

Revert each of them:

```console
kubectl ate revert actor grace -a {{ATESPACE}}
```

```console
kubectl ate revert actor frank -a {{ATESPACE}}
```

```console
curl localhost:8006/state
```

```console
curl -X POST localhost:8006/chat -d '{"message": "How fast does the kettle boil?"}'
```

Grace is back at her last snapshot in storage, and Frank at his. What each
of them did after that is lost: the
conversation, and also what they wrote to their volumes. A durable directory
is saved with a snapshot. It is not saved as it is written.

That is the rule to design around. An actor is as safe as its last snapshot
in storage. Suspend with `--mode=sync` when something worth keeping has
happened.

If `kubectl ate get actors` shows another actor as crashed, it was running
too. Revert it the same way.

Press **Check my work**.
