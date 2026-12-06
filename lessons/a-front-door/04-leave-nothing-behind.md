---
title: Leave nothing behind
part: The door
summary: Close the door properly, and delete a user who leaves.
files: [frontdoor.py]
check: leave_nothing_behind
hints:
  - "`close()` loops over `list(users.values())`. For an entry that is awake it runs `ate(\"suspend\", \"actor\", entry[\"actor\"], \"--mode=sync\")` and sets `awake` to false."
  - "`forget(user)` starts with `entry = users.get(user)`, and returns `False` when that is `None`. Then `deleted, _ = ate(\"delete\", \"actor\", entry[\"actor\"])`, and it returns `False` when `deleted` is false."
  - "After a delete that worked: stop the proxy if there is one, with `if entry[\"proxy\"]:` and under it `entry[\"proxy\"].terminate()`. Then `users.pop(user, None)`, and return `True`."
  - "A user the door has not talked to since it started has no proxy: `entry[\"proxy\"]` is `None`, and calling `terminate()` on it fails. That is what the `if` is for."
---
## When the door closes

Stop the door now, and the actors it woke keep running. They hold the
worker, and nobody is left to suspend them. A program that wakes actors has
to put them back.

When the door stops, it runs `close()`. That is the place.

## Your turn

1. Write `close()`. For every user whose actor is awake, suspend it and note
   that it is no longer awake. Use `--mode=sync` this time. The door is going
   away, so nothing will notice later if a snapshot never reached storage.
   Loop over `list(users.values())`, as in `suspend_idle()`: a message that
   arrives while the door closes may still add a user.

2. Write `forget(user)`, for a user who leaves for good:

   - look the user up in `users`, and return `False` if they are not there,
   - delete their actor, and return `False` if that did not work,
   - stop their proxy, if the door opened one. For a user it has not talked
     to since it started, `entry["proxy"]` is `None`,
   - take the user out of `users`, and return `True`.

   The order matters. A user whose actor could not be deleted must stay in
   `users`, or the door would lose track of an actor that still exists.
   Deleting an actor deletes its snapshot and its egress policy with it.

## Try it

Stop the door, start it again, and wake two actors:

```console
python3 frontdoor.py
```

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/ada -d '{"message": "Hello again."}'
```

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/ben -d '{"message": "Hello again."}'
```

Now stop the door with its stop button, and look at once:

```console
kubectl ate get actors -a {{ATESPACE}}
```

No user's actor is running. The door suspended them on its way out.

Start the door once more, and let Dora go:

```console
python3 frontdoor.py
```

```console
curl -X DELETE localhost:{{FRONT_DOOR_PORT}}/users/dora
```

```console
kubectl ate get actors -a {{ATESPACE}}
```

Her actor is gone.

## What a real service does differently

Your door has the shape of a real one. Three things would change:

- **It calls the API.** Substrate's control plane has an API for everything
  `kubectl ate` does. A service calls it directly, and sends each message
  through the router with the actor's name in a header, with no proxy per
  actor.
- **It keeps its users in a database.** Your door remembers them in a
  Python dict, and asks Substrate again when it starts.
- **It expects to be told "no room".** A user who arrives when every worker
  is full should be asked to wait, or the pool should grow.

Press **Check my work**.
