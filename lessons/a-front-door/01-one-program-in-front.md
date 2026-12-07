---
title: One program in front
part: The door
summary: Let a program of yours create an actor the first time a user shows up.
files: [frontdoor.py]
check: one_program_in_front
hints:
  - "`ate(\"get\", \"actor\", actor)` returns two values. The first is true when the actor exists."
  - "Create the actor with `created, _ = ate(\"create\", \"actor\", actor, \"--template\", TEMPLATE, \"--tag\", TAG)`, and return `False` when `created` is false."
  - "Create its policy with `allowed, _ = ate(\"create\", \"egress-policy\", actor, \"-f\", POLICY_FILE)`. When `allowed` is false, run `ate(\"delete\", \"actor\", actor)` and return `False`."
  - "After the policy, wait with `time.sleep(POLICY_SECONDS)`, and return `True`. Return `True` straight away when the actor already exists."
  - "The check also wants a user's actor on your cluster. Start the door with `python3 frontdoor.py` and send a message as a user."
---
## From commands to a program

This chapter starts from the agent and the cluster as "Save points and
copies" left them.

You have created every actor by hand: one command for the actor, one for its
policy, one for its proxy. A real service has users arriving at any moment,
and no person at the keyboard. A program does those steps.

That program is the **front door**. Users talk to the door. For each user
the door finds their actor, or makes one, and passes the message on.

Everything `kubectl ate` does is a call to Substrate's API, and a service in
production makes those calls directly. Substrate has no Python client yet,
so your door runs `kubectl ate` itself. The steps are the same either way.

## Make room first

```console
kubectl ate suspend actor frank -a {{ATESPACE}}
```

```console
kubectl ate suspend actor grace -a {{ATESPACE}}
```

## Look at the door

`frontdoor.py` is open in the editor. Most of it is written:

- `ate(...)` runs one `kubectl ate` command in your atespace. It returns
  whether the command worked, and what it printed. The comment above it
  lists the commands this chapter uses, each written as a call to `ate`.
- `users` is what the door remembers about each user.
- Below the line marked "The plumbing" are the web server, and the code that
  opens a proxy to an actor and passes a message through it.

Four functions near the top are yours to write, one or two per step.

## Your turn

Write `ensure_actor(actor)`. It is called with the name of a user's actor
before the first message is passed on, and it must leave that actor ready:

1. Ask Substrate whether the actor exists. If it does, return `True`.
2. Otherwise create it, from `TEMPLATE` and starting from `TAG`, so the new
   user gets a copy of the briefed agent. If that does not work, return
   `False`.
3. Give it the egress policy in `POLICY_FILE`. If that does not work, delete
   the actor again and return `False`. An actor without a policy cannot
   reach the model, and the next message should start afresh.
4. Wait `POLICY_SECONDS`, because a new policy takes a few seconds to apply,
   and return `True`.

A program that runs unattended has to look at the result of every call.
Each `ate(...)` returns whether it worked.

The first of those calls looks like this:

```python
    exists, _ = ate("get", "actor", actor)
```

## Try it

Start the door. It listens on port {{FRONT_DOOR_PORT}}:

```console
python3 frontdoor.py
```

Send a message as a user called Ada. The first message takes about ten
seconds, because the door makes her actor first:

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/ada -d '{"message": "How fast does the kettle boil?"}'
```

She gets the answer of a briefed agent, although nobody created an actor for
her by hand. Look at what the door did:

```console
kubectl ate get actors -a {{ATESPACE}}
```

```console
curl localhost:{{FRONT_DOOR_PORT}}/users
```

There is an actor named `{{USER_PREFIX}}ada`. Her second message is quick:

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/ada -d '{"message": "And how much water is that?"}'
```

Press **Check my work**.
