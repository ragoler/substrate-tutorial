Concepts
- Egress: an actor has no network access without an egress policy. A policy belongs to one actor. All outbound traffic goes through the egress gateway. For https rules the gateway terminates TLS, so the actor must trust the gateway CA through a trust bundle.
- With Vertex AI the Secret holds an access token made from the learner's own Google sign-in. It is not limited to Gemini: while it works, about an hour, it can do whatever the learner's account can, and the tutorial renews it every 30 minutes. Whoever can read Secrets in {{SECRET_NAMESPACE}} can use it. Say so when the learner asks what is in the Secret or whether it is safe, and advise a cluster they do not share.
- Credential injection: an https rule can replace a request header with a value from a Kubernetes Secret, so the credential never enters the actor. The course reaches Gemini either through Vertex AI (header Authorization, prefix "Bearer ", a short-lived access token) or through the Gemini API (header x-goog-api-key, an API key). The lesson text shows which one applies.

Names this chapter uses
image {{IMAGE_NAME}} with tag v2; template {{TEMPLATE_V2}}; actor carol (proxy port 8002); Secret {{SECRET_NAME}} with key {{SECRET_KEY}} in namespace {{SECRET_NAMESPACE}}.

Commands
kubectl ate create egress-policy ACTOR -a ATESPACE -f FILE | get egress-policy ACTOR -a ATESPACE -o yaml | delete egress-policy ACTOR -a ATESPACE
kubectl create namespace NAME; kubectl create secret generic NAME -n NAMESPACE --from-file=KEY=FILE; kubectl rollout restart deployment/k8s-credential-provider -n ate-system

ActorTemplate manifest, the fields this chapter adds
containers: [{env: [{name, value}], volumeMounts: [{name, mountPath}]}]
volumes: [{name, systemInfo: {dataSources: [{trustBundle: {names: [egress-mitm.ate.dev, system-roots.ate.dev], path}}]}}]

Egress policy manifest
rules:
- https:
    hostnames: [HOST]
    effects:
      replaceHeaders:
      - header: HEADER-NAME
        prefix: "OPTIONAL PREFIX "
        credentialUri: ate-secret://k8s.io/default/NAMESPACE/SECRET/KEY

Common causes
- curl "connection refused" on 8002: the proxy for carol is not running.
- "[model error] ... Name or service not known" from the agent: the actor has no egress policy for that hostname. A new policy takes about five seconds to apply.
- "[model error] HTTP 400 ... API key not valid" (Gemini API) or "[model error] HTTP 401" (Vertex AI): the request reaches Google but carries the placeholder. The policy has no replaceHeaders yet, or its header name or prefix does not match. With Vertex AI, an HTTP 401 after it worked for a while means the access token in the Secret expired. The tutorial renews it in place every 30 minutes while it runs and when it starts, so this happens only after the tutorial was stopped for a while: it clears within a minute of starting. Deleting the Secret and creating it again with the lesson's command also puts in a fresh token.
- "[model error] HTTP 403" after adding replaceHeaders: the credential provider refused. The k8s-credential-provider-namespace-policy ConfigMap does not list the atespace and namespace, or the provider was not restarted after the change.
- Certificate verification errors: SSL_CERT_FILE does not point at the mounted trust bundle file.
