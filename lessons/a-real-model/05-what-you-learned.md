---
title: What you learned
part: Wrap-up
summary: A summary of the chapter, the commands worth keeping, and where to go next.
needs_cluster: false
---
## You finished the chapter

Your chat agent now answers with a real model. On top of what the first
chapter gave it:

- it can reach one host on the internet and nothing else,
- and its {{CREDENTIAL}} is added by the gateway, out of the agent's reach.

A suspended agent still wakes with its conversation intact, and now asks the
model with it.

## The ideas

- **The network is closed by default.** An egress policy lists the hosts one
  actor may call. Everything else stays blocked.
- **Credentials stay outside the actor.** The egress gateway adds them to
  requests on the way out, so they are never in your code, the image, the
  template, or a snapshot.
- **A new version is a new template.** Version 2 of the image got its own
  template and its own actor. Nothing running was changed in place.

## Commands worth keeping

Control what an actor may reach:

```console
kubectl ate create egress-policy carol -a {{ATESPACE}} -f egress-policy.yaml
```

```console
kubectl ate get egress-policy carol -a {{ATESPACE}} -o yaml
```

```console
kubectl ate delete egress-policy carol -a {{ATESPACE}}
```

Start an actor from the new template:

```console
kubectl ate create actor carol -a {{ATESPACE}} --template {{TEMPLATE_V2}}
```

## Where to read more

These links go to the documentation for Substrate {{SUBSTRATE_VERSION}}, the
version this course uses.

- [Egress traffic](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/egress-traffic.md)
  and [credential injection](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/egress-credential-injection.md):
  the full story behind this chapter.
- [The trust bundle](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/egress-trust-bundle.md):
  how an actor comes to trust the gateway.

## What comes next

Your agent keeps everything it knows in memory. In the next chapter, **State
that lasts**, it gets files of its own on a volume. You see what each kind
of snapshot keeps, and you move a living actor to a new version of the agent
without losing its data.

Press **Course map** to go on.

## Other ways to go on

- **Make it yours.** Change `think()` or what the agent tells the model,
  build a new version, and give it a new template. You know every step.
- **Decide who may do what.** So far you used one shared identity. The
  [authentication](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/authentication.md)
  and [authorization](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/authorization.md)
  guides cover real users and roles.
- **Watch it run.** The [observability guide](https://github.com/agent-substrate/substrate/blob/{{SUBSTRATE_VERSION}}/docs/guides/observability.md)
  covers metrics and logs.

## Before you leave

Your cluster is still running, and the next chapter uses it. If you want to
stop here instead, and the tutorial created the cluster, press the cluster
button at the top right of this page and choose **Delete this cluster**.
Your files stay in the `workspace` folder either way.
