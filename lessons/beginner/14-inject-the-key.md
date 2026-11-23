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
The end of this step shows how to replace it.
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

Now put everything from this chapter together. Suspend Carol, then ask her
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
## When the token expires

In about an hour Carol's replies will turn into `[model error] HTTP 401`.
The fix shows why keeping the credential outside the actor matters. Replace
the Secret, and nothing else:

```console
kubectl delete secret {{SECRET_NAME}} -n {{SECRET_NAMESPACE}}
```

```console
kubectl create secret generic {{SECRET_NAME}} -n {{SECRET_NAMESPACE}} --from-file={{SECRET_KEY}}={{CREDENTIAL_FILE}}
```

The tutorial puts a fresh token in that file each time you run the command.
Within about ten seconds Carol works again. You did not rebuild the image,
change the template, or restart the actor. A real service would do the same
with a credential that renews itself.
{{/if}}

## What you built

A chat agent in plain Python, running on Substrate, where:

- every user gets a private copy with its own memory,
- a copy uses hardware only while it is busy and wakes in a fraction of a
  second,
- it can reach one host on the internet and nothing else,
- and its {{CREDENTIAL}} is added by the gateway, out of the agent's reach.

Press **Check my work** to finish the chapter.
