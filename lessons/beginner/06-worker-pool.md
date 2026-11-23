---
title: Add capacity
part: Basics
summary: Create a pool of workers for your agents to run on.
files: [workerpool.yaml]
check: worker_pool
hints:
  - "`replicas` is the number of worker pods. One is enough for this course."
  - "The label goes under `metadata.labels`: `{{POOL_LABEL_KEY}}: {{POOL_LABEL_VALUE}}`."
  - "Under `limits`, set `cpu: \"1\"` and `memory: 1Gi`. After applying, the worker pod needs about 20 seconds to start."
---
## Workers are the hardware

Actors need somewhere to run. That place is a **worker**: a pod that is
already started and waiting, so that waking an actor never has to wait for a
pod to boot.

You do not create workers one by one. You describe a **WorkerPool**, and
Substrate keeps that many workers running. A WorkerPool is a regular
Kubernetes object, so you create it with `kubectl apply`.

Three things about a pool matter:

- **How many workers** it keeps warm.
- **How big each worker is.** A worker's CPU and memory limits are a budget.
  Every actor running on the worker takes a slice of it, and the worker can
  host actors until the budget is used up.
- **Its labels.** Later you will tell your agents which pools they may use
  by naming a label.

Each actor runs in its own sandbox inside the worker. This pool uses the
gVisor sandbox, which is installed with Substrate.

## Your turn

`workerpool.yaml` is open in the editor with three blanks marked `TODO`:

1. Ask for **1** worker.
2. Give the pool the label `{{POOL_LABEL_KEY}}: {{POOL_LABEL_VALUE}}`.
3. Give each worker **1 CPU** and **1Gi** of memory as its limits.

Then create the pool:

```console
kubectl apply -f workerpool.yaml
```

Watch the worker pod start. It takes about 20 seconds:

```console
kubectl get pods -n {{WORKER_NAMESPACE}}
```

Then ask Substrate what it sees:

```console
kubectl ate get workers
```

The `ACTORS`, `CPU(MILLICORES)`, and `MEMORY` columns read "allocated /
capacity". Right now nothing is allocated. The memory capacity is a little
under 1Gi because the worker keeps some for itself.

Press **Check my work** once the worker is active.
