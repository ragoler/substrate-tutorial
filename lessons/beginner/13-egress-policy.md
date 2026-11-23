---
title: Open one door
part: A real model
summary: Allow the agent to reach the model's API, and nothing else.
files: [egress-policy.yaml]
check: egress_policy
hints:
  - "The rule is an `https` entry whose `hostnames` list contains `{{MODEL_HOST}}`."
  - "Create it with `kubectl ate create egress-policy carol -a {{ATESPACE}} -f egress-policy.yaml`. The policy belongs to one actor."
  - "A new policy takes about five seconds to apply. If the reply still says the name cannot be resolved, send the message again."
---
## Egress policies

An **egress policy** lists the destinations one actor may reach. It belongs
to that actor. No policy means no network at all, which is what Carol has
now. With a policy, anything not listed stays blocked.

A policy is a list of rules. The kind you need is an `https` rule, which
names hostnames. For an `https` rule the gateway reads the request, which is
what lets it enforce rules about the request itself. You already set Carol
up to trust the gateway for exactly this.

## Your turn

`egress-policy.yaml` is open in the editor. Write one rule that allows HTTPS
to {{MODEL_SERVICE}}, whose host is `{{MODEL_HOST}}`.

Give the policy to Carol:

```console
kubectl ate create egress-policy carol -a {{ATESPACE}} -f egress-policy.yaml
```

Look at what Substrate stored. It filled in port 443 for you:

```console
kubectl ate get egress-policy carol -a {{ATESPACE}} -o yaml
```

Wait about five seconds for the policy to take effect, then try again:

```console
curl -X POST localhost:8002/chat -d '{"message": "My name is Ada. Say hello."}'
```

## A better failure

The error changed. The request now reaches Google, and Google answers
`{{REJECTED_ERROR}}`. Your agent sent the word `placeholder` as its
{{CREDENTIAL}}, because there is no `{{CREDENTIAL_ENV}}` inside the actor.

That is deliberate. You could put the real {{CREDENTIAL}} in the template as
an environment variable, and it would work. It would also sit in the
template for anyone to read, and in every snapshot of every actor. Substrate
has a better way, which is the last step.

Press **Check my work**.
