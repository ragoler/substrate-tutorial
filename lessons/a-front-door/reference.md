Concepts
- Front door: the learner's own Python program, frontdoor.py. Users send messages to it. For each user it makes sure an actor exists, opens a proxy to it, and passes the message on. It runs kubectl ate as a subprocess. A production service would call Substrate's API directly and route through the router with a header.
- The caller owns the lifecycle: Substrate wakes an actor on a request and never suspends one on its own. The door suspends actors that have been idle for IDLE_SECONDS.
- Request parking: when no worker has room for an actor, the router holds the request for about five seconds, then answers 503 "no worker has room for the actor". This course's worker has room for three actors.
- A new actor needs its own egress policy, which takes a few seconds to apply. The door waits POLICY_SECONDS after creating one.
- Deleting an actor also deletes its snapshot and its egress policy.

The program
- ate(*args) runs kubectl ate ARGS -a ATESPACE and returns (worked, text): the output when it worked, the error when it did not.
- A comment above ate() in frontdoor.py lists every kubectl ate command the chapter uses, written as a call to ate(). Point the learner there when they do not remember what a command looks like. A file made before that comment existed does not have it.
- users maps a user's name to {"actor", "awake", "last_used", "port", "proxy", "ready", "setup"}. The learner's functions use the first five.
- The learner writes four functions: ensure_actor(actor), suspend_idle(), close(), forget(user). Everything below the line "The plumbing" is given: adopt(), open_proxy(), reach(), chat(), watch(), and the web server.
- ensure_actor: get actor, and return True when it exists; otherwise create actor --template TEMPLATE --tag TAG, and return False when that failed; create egress-policy -f POLICY_FILE, and when that failed delete the actor again and return False; sleep POLICY_SECONDS; return True.
- suspend_idle: for each entry that is awake and unused for more than IDLE_SECONDS, suspend actor, and set awake to False only when that worked. An actor whose suspend failed stays awake, so the door tries again.
- close: for each entry in list(users.values()) that is awake, suspend actor --mode=sync, and set awake to False.
- forget: look the user up, and return False when unknown; delete actor, and return False when that failed; terminate the proxy if there is one (entry["proxy"] is None for a user the door has not talked to since it started); pop the user; return True.
- The door serves POST /chat/NAME {"message": "..."}, GET /users, and DELETE /users/NAME, on port {{FRONT_DOOR_PORT}}. It reaches its actors through local ports from {{FIRST_ACTOR_PORT}} up.
- python3 frontdoor.py starts it from the console. Its stop button sends SIGTERM, on which the door runs close().
- On start the door asks Substrate which actors named {{USER_PREFIX}}NAME exist, and treats the running ones as awake.

Names this chapter uses
template {{TEMPLATE_V5}}; tag {{TAG_NAME}}; user actors {{USER_PREFIX}}ada, {{USER_PREFIX}}ben, {{USER_PREFIX}}cleo, {{USER_PREFIX}}dora; the egress policy file egress-policy.yaml from the chapter "A real model".

Commands
kubectl ate get actors -a ATESPACE; kubectl ate get workers
curl -X POST localhost:{{FRONT_DOOR_PORT}}/chat/NAME -d '{"message": "..."}'; curl localhost:{{FRONT_DOOR_PORT}}/users; curl -X DELETE localhost:{{FRONT_DOOR_PORT}}/users/NAME

Common causes
- The first message of a new user takes about ten seconds: the door creates the actor and waits for its policy.
- "[model error] ... Name or service not known" in a reply: the actor has no egress policy, or the door did not wait for it to apply.
- 503 "no worker has room for the actor": three actors are running. Before suspend_idle() is written, the learner has to suspend one by hand, or stop sending as more than three users.
- 502 "The door could not prepare an actor": ensure_actor returned False. It still returns False at the start of the chapter. Or the tag {{TAG_NAME}} or the template {{TEMPLATE_V5}} is missing.
- "That is already running" when starting the door: stop the running copy with its stop button first.
- Actors stay RUNNING after the door stops: close() is not written yet, or the door was killed before it finished.
- curl "Empty reply from server" on DELETE /users/NAME, with "'NoneType' object has no attribute 'terminate'" in what the door printed: forget() stops a proxy that does not exist. A user the door only knows from Substrate has entry["proxy"] set to None. Test it with an if first.
- The door reaches each actor through a local port of its own, counted up from {{FIRST_ACTOR_PORT}}. A port is not used twice while the door runs.
- A user's actor is CRASHED: revert it with kubectl ate revert actor NAME -a ATESPACE.
