Concepts
- Actor: one running copy of the learner's program, with its state. Created SUSPENDED. A request through the router resumes it. States: ACTOR_STATE_SUSPENDED, RESUMING, RUNNING, SUSPENDING, CRASHED, DELETING, REVERTING.
- Worker: a pre-started pod that hosts several actors, each in its own gVisor sandbox. Its CPU and memory limits are a budget the actors on it share.
- WorkerPool: a Kubernetes object (apiVersion ate.dev/v1) that keeps N workers running. Created with kubectl apply. Templates find pools by the pool's metadata.labels.
- Atespace: a named group for actors and templates. Not a Kubernetes namespace.
- ActorTemplate: the recipe for actors. Immutable: to change it, delete and recreate. Creating one builds a golden snapshot, which new actors start from.
- Snapshot: a saved actor. With SNAPSHOT_FIDELITY_MEMORY it includes process memory.
- Wake-up probe: after each restore, Substrate polls an HTTP path until it answers 200.

Names this chapter uses
atespace {{ATESPACE}}; worker namespace {{WORKER_NAMESPACE}}; pool {{POOL_NAME}} with label {{POOL_LABEL_KEY}}: {{POOL_LABEL_VALUE}}; image {{IMAGE_NAME}} with tag v1; template {{TEMPLATE_V1}}; actors alice (proxy port 8000) and bob (8001).

Commands
kubectl ate get atespaces | create atespace NAME
kubectl ate create actor-template -f FILE | get actor-templates -a ATESPACE | get actor-template NAME -a ATESPACE -o yaml | delete actor-template NAME -a ATESPACE
kubectl ate create actor NAME -a ATESPACE --template TEMPLATE | get actors -a ATESPACE | get actor NAME -a ATESPACE | suspend actor NAME -a ATESPACE | resume actor NAME -a ATESPACE | revert actor NAME -a ATESPACE | delete actor NAME -a ATESPACE
kubectl ate proxy actor NAME [LOCAL:REMOTE] -a ATESPACE   (default 8000:80; keeps running)
kubectl ate logs actor NAME -a ATESPACE --source=containers   (only while RUNNING)
kubectl ate get workers
kubectl apply -f FILE; kubectl get pods -n NAMESPACE; kubectl get workerpool -n NAMESPACE
docker build --platform PLATFORM -t REGISTRY/{{IMAGE_NAME}}:TAG . ; docker push REGISTRY/{{IMAGE_NAME}}:TAG
docker inspect --format '{{index .RepoDigests 0}}' REGISTRY/{{IMAGE_NAME}}:TAG   (prints the digest name)

ActorTemplate manifest (YAML, not a Kubernetes object)
metadata: {atespace, name}
workerSelector: {matchLabels: {KEY: VALUE}}
containers: [{name, image (must be REPO@sha256:DIGEST, never a tag), wakeupProbe: {httpGet: {path, port}}}]
resources: {limits: {cpuMillicores, memoryBytes}}   (both required, integers)
snapshotConfig: {preferredFidelity: SNAPSHOT_FIDELITY_MEMORY}

Common causes
- Template ERROR or rejected: image not pinned by digest, image cannot be pulled, missing resources.limits, or the wake-up probe never answered 200 because the program does not listen on port 80.
- Actor CRASHED: the wake-up failed. kubectl ate revert actor returns it to SUSPENDED.
- curl "connection refused" on 8000 or 8001: the proxy for that actor is not running.
- "no ready atenet-router pods in ate-system", or kubectl that cannot reach the server: the cluster itself has a problem, not the learner's work. One of Substrate's pods can stay unready after the machine slept. The cluster's name at the top of the page turns red, and clicking it shows the problem and offers to fix it. Send the learner there. Do not look for a cause in their files.
- Code changes do not show up on the cluster: the image was not rebuilt and pushed, or the template still names the old digest.
- The digest name that docker inspect prints starts with another registry than the learner's, for example localhost:5001 on a GKE cluster: the same image was pushed to that registry before, and Docker lists it first. docker images --digests REGISTRY/{{IMAGE_NAME}} shows the digest for the right registry, and the name is REGISTRY/{{IMAGE_NAME}}@ followed by that digest. A failed check on the template also names the pushed image in full.
