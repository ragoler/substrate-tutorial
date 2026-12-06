---
title: Meet the cluster
part: Basics
summary: Look around a cluster that runs Substrate and create a place for your work.
files: []
check: meet_the_cluster
hints:
  - "Commands go in the console at the bottom right. Click a command in the lesson to copy it there, then press Enter."
  - "`kubectl ate` is the Substrate CLI. `kubectl ate get atespaces` lists atespaces and `kubectl ate create atespace NAME` makes one."
  - "The check wants an atespace named exactly `{{ATESPACE}}`."
---
## What you are about to build

In this course you build a chat agent and run it on Agent Substrate. Each of
your users gets their own copy of the agent, with its own conversation.

That kind of program is awkward to run. Every user needs a copy that stays
alive, because the copy holds the conversation. Yet most copies sit idle
almost all the time, waiting for their user to say something. Keeping a
container running for each one wastes nearly all of the hardware.

Substrate fixes this by separating two things:

- An **actor** is one copy of your program, with its state. Each user's agent
  is one actor.
- A **worker** is a pre-started sandbox host that actors run on.

An idle actor can be suspended. Substrate then saves it, memory included,
and frees its share of the worker. When a request arrives for it, Substrate
restores it onto a worker in a fraction of a second and delivers the
request. Your program never notices it was stopped.

## Look around

Your cluster already runs Substrate. Its parts live in the `ate-system`
namespace. List them:

```console
kubectl get pods -n ate-system
```

Each name in the list starts with the part of Substrate that pod belongs to.
The letters after it are added by Kubernetes and differ on every cluster.

The two parts you will use most:

- `ate-api-server` is the control plane. It keeps track of every actor and
  decides which worker runs it. `kubectl ate` talks to it.
- `atenet-router` is the way in. Requests for an actor arrive here and are
  passed to the worker that runs it.

The parts that do their work out of sight:

- `ate-controller` starts and stops workers. You meet it when you add a
  worker pool.
- `atelet` runs once on every node. It saves actors when they are suspended
  and restores them when they resume.
- `atenet-egress` is the way out. Everything an actor sends to the internet
  goes through it. The chapter "A real model" is about it.
- `k8s-credential-provider` hands `atenet-egress` the secrets it adds to
  outgoing requests, such as an API key.
- `ate-idp-server` publishes the keys that let other services verify an
  actor's identity. This course does not use it.
- `postgres` is the database where `ate-api-server` keeps its records.

On a local cluster you also see `rustfs`, which stores the saved actors, and
`rustfs-bucket-init`, which ran once to prepare that storage and now shows
`Completed`. On Google Cloud a storage bucket does that job, so these two are
absent.

There are no workers in the list. Workers run in a namespace of their own,
and you create them a few steps from now.

The tutorial keeps an eye on these parts for you. If one stops working, for
example after your machine slept for a few days, the cluster's name at the
top of the page turns red. Click it to see what is wrong and to fix it.

Substrate has its own command line, a `kubectl` plugin called `kubectl ate`.
Ask it for the list of **atespaces**:

```console
kubectl ate get atespaces
```

The list is empty. Every `kubectl ate` command also prints a warning that you
are acting as a shared identity. That is normal on a practice cluster, and
the console dims it.

## Your turn

An atespace is a named group that your actors belong to. An actor is known by
its atespace and its name together, so two teams can each have an actor
called `alice`.

Create the atespace this course uses, named `{{ATESPACE}}`:

```console
kubectl ate create atespace {{ATESPACE}}
```

Then press **Check my work**.
