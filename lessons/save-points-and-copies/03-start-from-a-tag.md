---
title: Start from a tag
part: Copies
summary: Start a new user from the briefed agent, and watch the two go their own ways.
files: []
check: start_from_a_tag
hints:
  - "Create Grace with both `--template {{TEMPLATE_V5}}` and `--tag {{TAG_NAME}}`."
  - "A copy has no egress policy of its own. Create one for Grace before you ask her anything."
  - "The check wants Grace running, started from the tag, with Frank's note and at least one message of her own."
---
## One briefing, many users

Until now a new actor started from its template's golden snapshot: a fresh
program that knows nothing. With `--tag`, a new actor starts from the tagged
snapshot instead. It wakes as a copy of Frank at the moment you tagged him,
with his memory and his files.

Nothing is copied when you create it. The new actor borrows the tag's
snapshot until its own first suspend, so a hundred users cost no more to
create than one.

## Your turn

Start an actor for Grace from the tag. The template must be the one the
snapshot was taken under:

```console
kubectl ate create actor grace -a {{ATESPACE}} --template {{TEMPLATE_V5}} --tag {{TAG_NAME}}
```

Open a proxy for her on port 8006 and look at her state:

```console
kubectl ate proxy actor grace 8006:80 -a {{ATESPACE}}
```

```console
curl localhost:8006/state
```

She has Frank's note and his two messages, and she has never been spoken
to. Her `actor` is `grace`: that came from the file, not from Frank's
memory.

Ask her about the kettle:

```console
curl -X POST localhost:8006/chat -d '{"message": "How fast does the kettle boil?"}'
```

It fails. The reply says the name of the model's host is not known. An
egress policy belongs to one actor, and a copy does not inherit Frank's.
Give Grace her own, wait a few seconds, and ask again:

```console
kubectl ate create egress-policy grace -a {{ATESPACE}} -f egress-policy.yaml
```

```console
curl -X POST localhost:8006/chat -d '{"message": "How fast does the kettle boil?"}'
```

She knows. From here on the two go their own ways. Tell Grace something,
then look at both:

```console
curl -X POST localhost:8006/notes -d '{"note": "This customer is called Ada."}'
```

```console
curl localhost:8006/state
```

```console
curl localhost:8005/state
```

Grace has two notes. Frank still has one.

## What a tag asks of you

- **The same template.** A snapshot can only wake under the template it was
  taken with. Try another one and Substrate refuses:

```console
kubectl ate create actor heidi -a {{ATESPACE}} --template {{TEMPLATE_V4}} --tag {{TAG_NAME}}
```

- **Keep the tag while copies borrow it.** An actor made from a tag needs
  the tag until its own first suspend. Substrate does not stop you from
  deleting a tag too early, and a copy that still borrows it cannot wake.

Press **Check my work**.
