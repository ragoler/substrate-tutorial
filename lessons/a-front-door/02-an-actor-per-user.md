---
title: An actor per user
part: The door
summary: Let more users in, and find out what happens when the worker is full.
files: []
check: an_actor_per_user
hints:
  - "Each user is just a different name in the address: `/chat/ben`, `/chat/cleo`."
  - "The check wants at least three users' actors on your cluster, each started from the tag `{{TAG_NAME}}` and with a policy of its own."
---
## More users

The door needs no change to serve more people. Send a message as two more
users:

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/ben -d '{"message": "My name is Ben. How fast does the kettle boil?"}'
```

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/cleo -d '{"message": "My name is Cleo. Is the kettle loud?"}'
```

Each has an actor and a conversation of their own:

```console
kubectl ate get actors -a {{ATESPACE}}
```

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/ben -d '{"message": "What is my name?"}'
```

## The worker is full

Three users, three running actors. Look at the worker:

```console
kubectl ate get workers
```

It hosts three actors, and nearly all of its memory is spoken for. Now a
fourth user arrives:

```console
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/dora -d '{"message": "Hello?"}'
```

After a wait, Dora gets an error: no worker has room for her actor. The
door created the actor. Substrate could not wake it.

Two things happened in that wait. The door spent a few seconds on the new
policy. Then Substrate's router held the request for five more seconds, in
case room appeared, before it gave up. That holding is called **request
parking**.

No room appeared, because nothing left. Ada, Ben, and Cleo sent their last
message a while ago, and their actors are still running. Substrate never
suspends an actor on its own: it cannot know whether your program is done
with it. The door knows. In the next step it acts on that.

Press **Check my work**.
