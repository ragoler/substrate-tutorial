---
title: Write the recipe
part: Basics
summary: Describe your agent to Substrate with an actor template.
files: [template.yaml]
check: actor_template
hints:
  - "The image is the whole digest name from the Package it step. Get it again with: `docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v1`"
  - "The wake-up probe is an `httpGet` with `path: /readyz` and `port: 80`."
  - "Templates cannot be edited. If yours is wrong, delete it with `kubectl ate delete actor-template {{TEMPLATE_V1}} -a {{ATESPACE}}`, fix the file, and create it again."
---
## A template is the recipe for an actor

An **ActorTemplate** tells Substrate how to make your kind of actor: which
image to run, how to tell it is awake, how big it is, and which workers it
may use. Every actor is made from a template, and many actors share one.

A template is not a Kubernetes object. It lives in Substrate's own control
plane, in an atespace, and you create it with `kubectl ate`.

`template.yaml` is open in the editor. Read it top to bottom:

- `metadata` names the template and puts it in your atespace.
- `workerSelector` picks pools by label. It names the label you gave your
  pool.
- `containers` holds your image and its **wake-up probe**.
- `resources.limits` is the size of one actor: the slice it takes from a
  worker's budget. `cpuMillicores: 250` is a quarter of a CPU.
- `snapshotConfig` says what a saved actor includes. `MEMORY` means the
  process's memory, which is where your conversation lives.

## Your turn

Fill in the two blanks marked `TODO`:

1. **The image.** Paste the full digest name of the image you pushed. If you
   no longer have it, ask Docker again:

```console
docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v1
```

2. **The wake-up probe.** Point it at the path and port your agent answers
   readiness on.

Then create the template:

```console
kubectl ate create actor-template -f template.yaml
```

## The golden snapshot

Creating a template sets something in motion. Substrate starts your image
once on a worker, waits for the wake-up probe to pass, saves that freshly
started process, and throws the temporary actor away. The saved copy is the
template's **golden snapshot**.

Every actor you create from this template starts from the golden snapshot
instead of booting the container. That is why a brand-new actor can answer
its first request in a fraction of a second.

Watch for it. The `GOLDEN TAG` column fills in after a few seconds:

```console
kubectl ate get actor-templates -a {{ATESPACE}}
```

If the `ERROR` column shows `ERROR`, press **Check my work** to see the
reason. Templates are immutable, so the fix is always the same: delete the
template, correct the file, and create it again.

```console
kubectl ate delete actor-template {{TEMPLATE_V1}} -a {{ATESPACE}}
```

Press **Check my work** when the golden tag is there.
