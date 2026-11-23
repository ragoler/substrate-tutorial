---
title: Denied by default
part: A real model
summary: Run the new agent on Substrate and watch its call to the model fail.
files: [template-v2.yaml]
check: denied_by_default
hints:
  - "The v2 digest comes from `docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v2`."
  - "`SSL_CERT_FILE` must be the mount path plus the file name: `{{TRUST_BUNDLE_DIR}}/{{TRUST_BUNDLE_FILE}}`."
  - "Wait for the golden tag before you create the actor. Then start a proxy on port 8002 and send carol a message. The failure is the point of this step."
---
## A new image needs a new template

Templates are immutable, so version 2 of your agent gets its own template,
`{{TEMPLATE_V2}}`. `template-v2.yaml` is open in the editor. It is your first
template with a new name and three blanks.

Before you fill them in, one fact about Substrate shapes this whole part of
the course: **an actor cannot reach the network unless you allow it, and
everything it sends goes through Substrate's egress gateway.** The gateway
is where rules are enforced. For the kind of rule you will write, the
gateway opens the HTTPS connection to the real server itself, so the actor
sees a certificate signed by the gateway, not by Google.

Your agent must therefore trust the gateway's certificate authority.
Substrate hands it over as a file, through a `systemInfo` volume, and
Python reads the location of its trusted certificates from the
`SSL_CERT_FILE` environment variable.

## Your turn

Fill in the blanks in `template-v2.yaml`:

1. **The image**: the digest name of version 2.

```console
docker inspect --format '{{index .RepoDigests 0}}' {{REGISTRY}}/{{IMAGE_NAME}}:v2
```

2. **The volume mount**: mount the volume named `trust` at
   `{{TRUST_BUNDLE_DIR}}`.

3. **The environment variable**: set `SSL_CERT_FILE` to the bundle file
   inside that directory, `{{TRUST_BUNDLE_DIR}}/{{TRUST_BUNDLE_FILE}}`.

The `volumes` section at the bottom is already written. It asks for two sets
of certificates in one file: the gateway's, and the usual public ones.

Create the template and wait for its golden tag:

```console
kubectl ate create actor-template -f template-v2.yaml
```

```console
kubectl ate get actor-templates -a {{ATESPACE}}
```

## Watch it fail

Create an actor for a third user, Carol, give her a proxy on port 8002, and
say hello:

```console
kubectl ate create actor carol -a {{ATESPACE}} --template {{TEMPLATE_V2}}
```

```console
kubectl ate proxy actor carol 8002:80 -a {{ATESPACE}}
```

```console
curl -X POST localhost:8002/chat -d '{"message": "My name is Ada. Say hello."}'
```

The reply is a `[model error]` saying the name could not be resolved. The
same code worked on your machine a minute ago.

Carol has no egress policy, so Substrate will not even look up the
hostname for her. Nothing your agent does can reach the outside world until
you say which destinations are allowed. That is the next step.

Press **Check my work**.
