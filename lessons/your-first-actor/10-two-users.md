---
title: Many users, one worker
part: Basics
summary: Give a second user their own agent and see both share a worker.
files: []
check: two_users
hints:
  - "Bob's proxy needs its own port: `kubectl ate proxy actor bob 8001:80 -a {{ATESPACE}}`."
  - "Alice answers on port 8000 and Bob on port 8001. Send each of them a different message."
  - "Both actors must be running for the check. If one is suspended, send it a message."
---
## A second user

One template, many actors. Create an agent for a second user:

```console
kubectl ate create actor bob -a {{ATESPACE}} --template {{TEMPLATE_V1}}
```

Alice's proxy is on port 8000, so give Bob's another port. The argument
`8001:80` means local port 8001 goes to the actor's port 80:

```console
kubectl ate proxy actor bob 8001:80 -a {{ATESPACE}}
```

Talk to each of them:

```console
curl -X POST localhost:8001/chat -d '{"message": "I am Bob"}'
```

```console
curl -X POST localhost:8000/chat -d '{"message": "I am Alice"}'
```

```console
curl localhost:8001/history
```

Bob's history has only Bob's conversation. The two actors are separate
processes in separate sandboxes, even though they came from the same
template.

## Where they run

```console
kubectl ate get actors -a {{ATESPACE}}
```

```console
kubectl ate get workers
```

Both actors are on the same worker pod. The worker shows two actors and two
slices of its budget in use. Each actor is 256Mi and the worker has a little
under 1Gi, so a third would fit and a fourth would have to wait for someone
to be suspended.

That is the arithmetic that makes Substrate worthwhile. A worker hosts as
many actors as are *active at once*. The actors that are asleep, which is
most of them most of the time, cost nothing but storage.

## What you have so far

You wrote an ordinary Python program, packaged it, and gave Substrate a
pool and a template. Now any number of users can each have a private copy
that remembers its conversation and only uses hardware while it is busy.

Press **Check my work**. Then press **Next** for a summary of the chapter
and a look at what comes after it.
