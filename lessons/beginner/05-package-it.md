---
title: Package it
part: Basics
summary: Put the agent in a container image and pin that image by its digest.
files: [Dockerfile, agent.py]
check: package_it
needs_cluster: false
hints:
  - "The two missing Dockerfile lines are `COPY agent.py .` and `CMD [\"python\", \"agent.py\"]`."
  - "Build first, then push. Both commands use the same name: `{{REGISTRY}}/{{IMAGE_NAME}}:v1`."
  - "If the push fails with a connection error, the registry is not reachable. On a local cluster it is a container named kind-registry."
---
## From a file to an image

Substrate runs containers, so your agent needs to be a container image in a
registry the cluster can pull from. Your registry is `{{REGISTRY}}`.

`Dockerfile` is open in the editor. A Dockerfile is a recipe: start from a
base image that has Python, add your file, and say which command to run.

## Your turn

1. Finish the `Dockerfile`. Two lines are missing: one that copies
   `agent.py` into the image, and one that runs it with `python`.

2. Build the image for the kind of machine your cluster runs on, and give it
   a name in your registry:

```console
docker build --platform {{PLATFORM}} -t {{REGISTRY}}/{{IMAGE_NAME}}:v1 .
```

3. Push it to the registry:

```console
docker push {{REGISTRY}}/{{IMAGE_NAME}}:v1
```

## Tags move, digests do not

`v1` is a **tag**, a label you can move. Build again tomorrow and `v1` can
point at a different image.

Substrate will not accept a tag. A saved actor is only valid for the exact
image it was saved from, so Substrate wants the image's **digest**, a
fingerprint of its content that can never point at anything else.

Ask Docker for the digest of what you pushed:

```console
docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v1
```

The answer looks like `{{REGISTRY}}/{{IMAGE_NAME}}@sha256:3f1a...`. That
whole string is the name Substrate will use for your image. You will need it
two steps from now, and you can always run this command again.

Press **Check my work**.
