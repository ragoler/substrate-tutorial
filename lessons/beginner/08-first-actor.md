---
title: Your first actor
part: Basics
summary: Create an actor from the template and talk to it.
files: []
check: first_actor
hints:
  - "Create the actor with `kubectl ate create actor alice -a {{ATESPACE}} --template {{TEMPLATE_V1}}`."
  - "The proxy command keeps running. It shows up above the console with a stop button. Leave it running while you send requests."
  - "If curl says the connection was refused, the proxy is not running. Start it again."
---
## Create one

A template is a recipe. An **actor** is one thing made from it. Make one for
your first user, Alice:

```console
kubectl ate create actor alice -a {{ATESPACE}} --template {{TEMPLATE_V1}}
```

Look at it:

```console
kubectl ate get actor alice -a {{ATESPACE}}
```

Its state is `ACTOR_STATE_SUSPENDED` and it has no worker. Nothing is
running. A new actor is only a record that points at the golden snapshot,
which is why you could create a million of them without using any memory.

## Send it a request

Requests for actors go through Substrate's router, which only accepts
clients it can identify. `kubectl ate proxy actor` is such a client. It opens
a port on your machine and forwards everything to one actor.

Start a proxy to Alice. It keeps running in the background, on port 8000:

```console
kubectl ate proxy actor alice -a {{ATESPACE}}
```

Now send the message. This is the same request you sent to your own machine
earlier, on a different port:

```console
curl -X POST localhost:8000/chat -d '{"message": "hello from the cluster"}'
```

The reply comes back from the cluster. In that one request the router
noticed Alice was asleep, asked the control plane to wake her, waited for
the wake-up probe, and delivered your message.

Look at the actor again, and at the worker:

```console
kubectl ate get actor alice -a {{ATESPACE}}
```

```console
kubectl ate get workers
```

Alice is `ACTOR_STATE_RUNNING` on your worker, and the worker shows one
actor and a slice of its memory in use.

You can also read what your program printed:

```console
kubectl ate logs actor alice -a {{ATESPACE}} --source=containers
```

Among the sandbox's own startup lines you will find your `POST /chat`.

Press **Check my work**.
