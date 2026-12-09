---
title: Inject the credential
part: A real model
summary: Let the gateway add the credential, so it never enters the actor.
files: [credential-grant.yaml, egress-policy.yaml]
check: inject_the_key
hints:
  - "The Secret is created from a file the tutorial keeps for you. Copy the command from the lesson as it is."
  - "In `credential-grant.yaml` the atespace is `{{ATESPACE}}` and the allowed namespace is `{{SECRET_NAMESPACE}}`. Apply it, then restart the provider."
  - "The simplest way to change a policy is to delete it with `kubectl ate delete egress-policy carol -a {{ATESPACE}}` and create it again from the changed file."
---
## The gateway holds the credential

Carol's requests already pass through the egress gateway. So let the
gateway add the {{CREDENTIAL}} on the way out. The agent keeps sending
`placeholder`, and the gateway replaces that header with the real
{{CREDENTIAL}} just before the request leaves for Google.

The {{CREDENTIAL}} then lives in exactly one place, a Kubernetes Secret that
the actor cannot read. It is not in your code, the image, the template, or
any snapshot.

Three things have to be true for that to work.

## 1. The {{CREDENTIAL}} is in a Secret

Create a namespace for secrets and put your {{CREDENTIAL}} in it. The file
in the command is where the tutorial keeps it:

```console
kubectl create namespace {{SECRET_NAMESPACE}}
```

```console
kubectl create secret generic {{SECRET_NAME}} -n {{SECRET_NAMESPACE}} --from-file={{SECRET_KEY}}={{CREDENTIAL_FILE}}
```

{{#if VERTEX}}
The file holds an access token the tutorial fetched just now with your
gcloud credentials. A token like this stops working after about an hour.
The tutorial renews it for you, as the end of this step explains.

Know what you are storing. This token is not limited to Gemini. While it
works, it can do in Google Cloud whatever your own account can do. Anyone
who can read Secrets in the `{{SECRET_NAMESPACE}}` namespace of this cluster
can copy it and act as you. On a cluster on your own machine that is only
you. On a cluster that other people can reach, it is all of them, so do
this step only on a cluster you do not share.
{{/if}}

## 2. Your atespace may use it

Substrate's credential provider is the only component that can read
Secrets, and it refuses every request by default. A cluster admin has to
say which atespace may use Secrets from which namespace. On your own
cluster, the admin is you.

`credential-grant.yaml` is open in the editor. Fill in the two blanks so
that atespace `{{ATESPACE}}` may read Secrets in `{{SECRET_NAMESPACE}}`.

> **On a cluster you share with others, stop here.** Applying this file
> replaces the cluster's whole grant list, and the restart interrupts
> credential injection for a moment. On a cluster the tutorial created for
> you, both are harmless.

Then apply it, and restart the provider so it loads the change:

```console
kubectl apply -f credential-grant.yaml
```

```console
kubectl rollout restart deployment/k8s-credential-provider -n ate-system
```

## 3. The policy says which header to replace

Open `egress-policy.yaml` and add an `effects` section to your rule:

```yaml
rules:
- https:
    hostnames: ["{{MODEL_HOST}}"]
    effects:
      replaceHeaders:
      - header: {{AUTH_HEADER}}
{{#if VERTEX}}
        prefix: "Bearer "
{{/if}}
        credentialUri: ate-secret://k8s.io/default/{{SECRET_NAMESPACE}}/{{SECRET_NAME}}/{{SECRET_KEY}}
```

{{#if VERTEX}}
The gateway replaces the whole `{{AUTH_HEADER}}` header with the `prefix`
followed by the Secret's value. The `credentialUri` names the Secret:
namespace, Secret name, and the key inside it.
{{/if}}
{{#if API_KEY}}
The gateway replaces the `{{AUTH_HEADER}}` header with the Secret's value.
The `credentialUri` names the Secret: namespace, Secret name, and the key
inside it.
{{/if}}

Replace Carol's policy with the new one:

```console
kubectl ate delete egress-policy carol -a {{ATESPACE}}
```

```console
kubectl ate create egress-policy carol -a {{ATESPACE}} -f egress-policy.yaml
```

## Talk to your agent

Give the changes about ten seconds, then:

```console
curl -X POST localhost:8002/chat -d '{"message": "My name is Ada. Say hello."}'
```

A real answer, from a real model, through a door you opened yourself.

Now put everything you have learned together. Suspend Carol, then ask her
something only the earlier conversation can answer:

```console
kubectl ate suspend actor carol -a {{ATESPACE}}
```

```console
curl -X POST localhost:8002/chat -d '{"message": "What is my name?"}'
```

She woke up, remembered the conversation, and asked the model, which
answered with your name.

{{#if VERTEX}}
## The token renews itself

An access token stops working after about an hour. Deleting the Secret and
creating it again would fix that, but Carol would have no credential in
between. So the tutorial does what a real service does: every 30 minutes,
and each time it starts, it puts a fresh token into the same Secret. The
Secret is updated in place and never deleted, the way `kubectl apply`
updates an object.

Substrate's credential provider rereads Secrets every ten seconds, so the
gateway picks up the new token on its own. Carol keeps answering throughout.
Nobody rebuilt the image, changed the template, or restarted the actor. That
is what keeping the credential outside the actor buys you.

If the tutorial was stopped for more than an hour, Carol's first replies
may be `[model error] HTTP 401`. Starting the tutorial renews the token, and
she works again within a minute.

Outside a tutorial you would not keep a one-hour token in a Secret. You
would store a long-lived API key there, or store nothing: the gateway can
inject a signed identity for the actor, called an actor JWT, which a cloud
provider can be set up to trust.
{{/if}}

## Finish

Press **Check my work**. Then press **Next** for a summary of what you
built, the commands worth keeping, and where to go from here.
