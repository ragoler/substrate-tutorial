Concepts
- Durable directory: a volume of the kind durableDir. It belongs to one actor. Its contents are part of every snapshot, at every fidelity, and come back when the actor wakes.
- Snapshot fidelity: snapshotConfig.preferredFidelity in the template. SNAPSHOT_FIDELITY_VOLUMES saves only durable directories. SNAPSHOT_FIDELITY_ROOTFS also saves files written elsewhere on the container's file system. SNAPSHOT_FIDELITY_MEMORY also saves process memory. With VOLUMES or ROOTFS the program starts from the beginning on every wake (a cold boot). Files in /tmp are kept only by MEMORY.
- Moving an actor: kubectl ate update actor NAME --template NEW points an existing actor at another template. The actor must be SUSPENDED, and the new template must declare the same volumes and volume mounts. On the next wake the actor cold-boots the new image with its durable directory attached. Its memory snapshot is not used.
- An egress policy belongs to one actor. A new actor has none, so its model calls fail with "Name or service not known" until one is created for it.
- Substrate never suspends an actor on its own. A worker has room for three of this course's actors at a time.

The agent in this chapter
- GET /notes, POST /notes {"note": "..."}: notes kept in DATA_DIR/notes.txt and sent to the model as a system instruction.
- From version 4: the conversation is kept in DATA_DIR/history.json, and GET /state answers {"notes", "messages", "answered_since_start"}. answered_since_start lives in memory only, so it shows 0 after a cold boot.
- DATA_DIR is "data" on the learner's machine and {{DATA_MOUNT}} in the templates of this chapter.

Names this chapter uses
images {{IMAGE_NAME}} with tags v3 and v4; templates {{TEMPLATE_V3}} and {{TEMPLATE_V4}}, which both keep SNAPSHOT_FIDELITY_MEMORY as their files came, and {{TEMPLATE_V4_LEAN}}, made only in the last step, which runs the version 4 image with SNAPSHOT_FIDELITY_VOLUMES; actors dave (proxy port 8003) and erin (8004).

Commands
kubectl ate update actor NAME --template TEMPLATE -a ATESPACE   (only while SUSPENDED)
kubectl ate suspend actor NAME -a ATESPACE

ActorTemplate manifest, the fields this chapter adds
containers: [{env: [{name: DATA_DIR, value: {{DATA_MOUNT}}}], volumeMounts: [{name: data, mountPath: {{DATA_MOUNT}}}]}]
volumes: [{name: data, durableDir: {}}]
snapshotConfig: {preferredFidelity: SNAPSHOT_FIDELITY_VOLUMES | SNAPSHOT_FIDELITY_ROOTFS | SNAPSHOT_FIDELITY_MEMORY}

Common causes
- preferredFidelity in template-v3.yaml and template-v4.yaml is SNAPSHOT_FIDELITY_MEMORY, and that is right. Never tell the learner to change it there. Only template-v4-lean.yaml, in the last step, asks for SNAPSHOT_FIDELITY_VOLUMES.
- "actor template not found" when suspending or waking an actor: its template was deleted. An actor finds its template by name, so creating the template again under the same name is enough. The actor keeps its volume and starts from the beginning.
- "actor must be ACTOR_STATE_SUSPENDED to change its actor template": suspend the actor first.
- "volumes differ between the current and the new actor template": the new template lacks the data volume or its mount, or names them differently.
- HTTP 503 "no worker has room for the actor" after about five seconds: three actors are already running. Suspend one that is not in use.
- /state shows messages 0 right after moving dave to version 4: expected once. Version 3 kept the conversation only in memory, and memory does not move to a new version.
- /notes is empty on the cluster but full on the learner's machine: the two are separate. Notes on the machine sit in the workspace's data folder, and each actor has its own volume.
- curl "connection refused" on 8003 or 8004: the proxy for that actor is not running.
