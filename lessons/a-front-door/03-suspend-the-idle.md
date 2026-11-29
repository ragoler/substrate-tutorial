---
title: Suspend the idle
part: The door
summary: Make the door suspend the actors nobody is talking to.
files: [frontdoor.py]
check: suspend_the_idle
hints:
  - "Loop over `list(users.values())`. An entry is idle when `time.time() - entry[\"last_used\"] > IDLE_SECONDS`."
  - "Only suspend an entry whose `\"awake\"` is true, with `ate(\"suspend\", \"actor\", entry[\"actor\"])`."
  - "Set `entry[\"awake\"] = False` when the suspend worked, so the door does not suspend the same actor every few seconds."
  - "The check also wants a user's actor on your cluster that has been suspended. Start the door again and wait half a minute."
---
## Who decides that an actor is idle

Only the door sees every message, so only the door knows how long each user
has been quiet. It already writes that down: every message updates
`last_used`, and marks the user's actor as `awake`.

The door also has a loop, `watch()`, that calls `suspend_idle()` every few
seconds. That function is empty. Fill it in, and idle actors give their room
back.

## Your turn

Write `suspend_idle()`. For every user the door knows:

- if their actor is awake, and
- their last message is more than `IDLE_SECONDS` old,

suspend the actor, and note that it is no longer awake. Only note that when
the suspend worked.

A plain suspend is the right kind here. It is quick, and the next message
wakes the actor again.

## Try it

Stop the door with its stop button above the console, and start it again:

```console
python3 frontdoor.py
```

It says how many users it knows. The door forgot everything when it stopped,
so on start it asks Substrate which users have an actor, and which of those
are running.

Wait half a minute, then look:

```console
kubectl ate get actors -a {{ATESPACE}}
```

```console
curl localhost:{{FRONT_DOOR_PORT}}/users
```

The users' actors are suspended, and the worker is empty. Now Dora gets in:

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/dora -d '{"message": "Hello? How fast does the kettle boil?"}'
```

And a user whose actor was suspended does not notice. The message wakes it:

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/ben -d '{"message": "What is my name?"}'
```

One worker now serves more users than it has room for at once. It only has
to fit the ones who are talking.

Press **Check my work**.
