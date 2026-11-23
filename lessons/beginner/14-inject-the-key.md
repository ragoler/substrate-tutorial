---
title: Inject the key
part: A real model
summary: Let the gateway add the API key, so it never enters the actor.
files: [credential-grant.yaml, egress-policy.yaml]
check: inject_the_key
hints:
  - "Save your Gemini key in Settings first. The Secret is created from the file the tutorial keeps it in."
  - "In `credential-grant.yaml` the atespace is `{{ATESPACE}}` and the allowed namespace is `{{SECRET_NAMESPACE}}`. Apply it, then restart the provider."
  - "The policy cannot be edited in place here. Delete it with `kubectl ate delete egress-policy carol -a {{ATESPACE}}` and create it again from the changed file."
---
## The gateway holds the key

Carol's requests already pass through the egress gateway. So let the
gateway add the key on the way out. The agent keeps sending `placeholder`,
and the gateway replaces that header with the real key just before the
request leaves for Google.

The key then lives in exactly one place, a Kubernetes Secret that the actor
cannot read. It is not in your code, the image, the template, or any
snapshot.

Three things have to be true for that to work.

## 1. The key is in a Secret

Create a namespace for secrets and put your key in it. The file path is
where Settings saved your key:

```console
kubectl create namespace {{SECRET_NAMESPACE}}
```

```console
kubectl create secret generic {{SECRET_NAME}} -n {{SECRET_NAMESPACE}} --from-file={{SECRET_KEY}}={{GEMINI_KEY_FILE}}
```

## 2. Your atespace may use it

Substrate's credential provider is the only component that can read
Secrets, and it refuses every request by default. A cluster admin has to
say which atespace may use Secrets from which namespace. On your own
cluster, the admin is you.

`credential-grant.yaml` is open in the editor. Fill in the two blanks so
that atespace `{{ATESPACE}}` may read Secrets in `{{SECRET_NAMESPACE}}`.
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
    hostnames: ["{{GEMINI_API_HOST}}"]
    effects:
      replaceHeaders:
      - header: x-goog-api-key
        credentialUri: ate-secret://k8s.io/default/{{SECRET_NAMESPACE}}/{{SECRET_NAME}}/{{SECRET_KEY}}
```

The `credentialUri` names the Secret: namespace, Secret name, and the key
inside it. Replace Carol's policy with the new one:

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

## What you built

A chat agent in plain Python, running on Substrate, where:

- every user gets a private copy with its own memory,
- a copy uses hardware only while it is busy and wakes in a fraction of a
  second,
- it can reach one host on the internet and nothing else,
- and its API key is added by the gateway, out of the agent's reach.

Press **Check my work** to finish the chapter.
