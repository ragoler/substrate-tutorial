Concepts
- Tag: a named copy of a suspended actor's snapshot. It belongs to the atespace and outlives the actor. kubectl ate get tags also lists the golden snapshot of every template, as a published tag with a long name.
- Starting from a tag: kubectl ate create actor NAME --template T --tag TAG makes an actor that wakes as a copy of the tagged actor, with its memory and its files. The template must be the one the snapshot was taken under. The new actor borrows the tag's snapshot until its own first suspend, so the tag must not be deleted before that.
- A copy does not inherit the source actor's egress policy. Its model calls fail with "Name or service not known" until it has its own.
- Actor identity: a systemInfo volume with an actorMetadata data source writes the actor's name to a file. The agent reads it on every request, so a copy reports its own name even though its memory came from another actor.
- Suspend modes: a plain suspend returns once the snapshot is on the node, and Substrate uploads it to storage a few minutes later. kubectl ate suspend actor NAME --mode=sync returns once the snapshot is in storage.
- Revert: kubectl ate revert actor NAME discards what the actor is doing and returns it, SUSPENDED, to its last snapshot in storage. Memory and the durable directory both go back. Accepted while RUNNING or CRASHED. It cannot be undone.
- Crash: when a worker pod goes away, every actor running on it becomes ACTOR_STATE_CRASHED. Suspended actors are unaffected. A crashed actor does not wake on a request: the router answers 503 and kubectl ate resume actor is refused. Revert it, then send a request.
- A durable directory is saved with each snapshot, not as it is written. What an actor wrote after its last snapshot in storage is lost in a revert or a crash.

The agent in this chapter
- Version 5 adds "actor" to GET /state: the actor's name, read from the file ACTOR_NAME_FILE names. On the learner's machine it answers "local".

Names this chapter uses
image {{IMAGE_NAME}} with tag v5; template {{TEMPLATE_V5}}; actors frank (proxy port 8005) and grace (8006); tag {{TAG_NAME}}, taken from frank.

Commands
kubectl ate suspend actor NAME -a ATESPACE --mode=sync
kubectl ate create tag TAG -a ATESPACE --actor NAME | get tags -a ATESPACE | delete tag TAG -a ATESPACE
kubectl ate create actor NAME -a ATESPACE --template TEMPLATE --tag TAG
kubectl ate revert actor NAME -a ATESPACE
kubectl delete pod --all -n {{WORKER_NAMESPACE}}; kubectl get pods -n {{WORKER_NAMESPACE}}

ActorTemplate manifest, the fields this chapter adds
containers: [{env: [{name: ACTOR_NAME_FILE, value: {{ACTOR_INFO_DIR}}/{{ACTOR_NAME_FILE}}}], volumeMounts: [{name: actor, mountPath: {{ACTOR_INFO_DIR}}}]}]
volumes: [{name: actor, systemInfo: {dataSources: [{actorMetadata: {items: [{field: ACTOR_METADATA_FIELD_NAME, path: {{ACTOR_NAME_FILE}}}]}}]}}]

Common causes
- "source Tag must be taken from an actor with ActorTemplate uid ...": the --template is not the one the tagged actor used. Use {{TEMPLATE_V5}}.
- "volumes differ between the current and the new actor template" when moving dave to {{TEMPLATE_V5}}: expected. That template has one more volume. Create a new actor instead.
- HTTP 503 "AssignWorker prerequisite not met ... ACTOR_STATE_CRASHED": the actor crashed. Revert it.
- After a revert the actor has lost more than expected: its last snapshot in storage is older than the learner thought. A plain suspend is not a save point until Substrate has uploaded it. Use --mode=sync.
- HTTP 503 "no worker has room for the actor": three actors are already running. Suspend one.
- curl "connection refused" on 8005 or 8006: the proxy for that actor is not running.
