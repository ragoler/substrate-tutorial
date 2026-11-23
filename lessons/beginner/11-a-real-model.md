---
title: A real model
part: A real model
summary: Replace the stand-in reply with a call to Gemini.
files: [agent.py, Dockerfile]
check: a_real_model
hints:
  - "The credential line is `CREDENTIAL = os.environ.get(\"{{CREDENTIAL_ENV}}\", \"placeholder\")`."
  - "In `think()`, turn each history entry into `{\"role\": ..., \"parts\": [{\"text\": entry[\"text\"]}]}`. Gemini calls the agent's role `model`, so map `agent` to `model`. Then add the new message as a `user` entry and return `call_model(contents)`."
  - "Build and push with the tag `v2` this time: `{{REGISTRY}}/{{IMAGE_NAME}}:v2`."
---
## Give the agent a brain

So far `think()` only repeats what it hears. Now it will ask a real model,
Gemini, through {{MODEL_SERVICE}}. It sends the whole conversation each time,
so the model has context.

{{#if VERTEX}}
You reach Gemini with your Google Cloud credentials, so there is no key to
create. The tutorial asks gcloud for a short-lived **access token** whenever
one is needed. If that ever fails, run
`gcloud auth application-default login` in a terminal.
{{/if}}
{{#if API_KEY}}
You need a Gemini API key for this part. Create one at
[aistudio.google.com/apikey](https://aistudio.google.com/apikey), then open
**Settings** at the top of this page and paste it. The tutorial keeps it in a
file on your machine and never shows it again.
{{/if}}

## Your turn

1. Add this helper to `agent.py`, above `think()`. It makes the HTTPS call
   and turns any failure into a reply that starts with `[model error]`, so
   you can see what went wrong by chatting:

```python
import urllib.error
import urllib.request

MODEL = "{{GEMINI_MODEL}}"
# MODEL_URL can be overridden for tests. Normally it is {{MODEL_SERVICE}}.
MODEL_URL = os.environ.get(
    "MODEL_URL",
    f"{{MODEL_URL_FSTRING}}",
)
CREDENTIAL = "TODO"


def call_model(contents):
    """Sends a conversation to the model and returns its reply as text.

    contents is a list such as
    [{"role": "user", "parts": [{"text": "hello"}]},
     {"role": "model", "parts": [{"text": "hi there"}]}]
    """
    request = urllib.request.Request(
        MODEL_URL,
        data=json.dumps({"contents": contents}).encode(),
        headers={"Content-Type": "application/json", {{AUTH_HEADER_PY}}},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = json.load(response)
        return body["candidates"][0]["content"]["parts"][0]["text"]
    except urllib.error.HTTPError as err:
        detail = err.read().decode(errors="replace")[:300]
        return f"[model error] HTTP {err.code}: {detail}"
    except Exception as err:
        return f"[model error] {type(err).__name__}: {err}"
```

2. Set `CREDENTIAL`. Read it from the environment variable
   `{{CREDENTIAL_ENV}}`, and when that variable is not set, use the literal
   word `placeholder`. The reason for the placeholder becomes clear in three
   steps.

3. Rewrite `think()`. Build `contents` from the history, add the new
   message as the last `user` entry, and return what `call_model()` gives
   back. Gemini calls the agent's side of the conversation `model`.

## Try it on your machine

When you run `python3 agent.py` here, the console passes your {{CREDENTIAL}}
to it as `{{CREDENTIAL_ENV}}`. Stop any old copy, then:

```console
python3 agent.py
```

```console
curl -X POST localhost:{{LOCAL_AGENT_PORT}}/chat -d '{"message": "My name is Ada. Say hello."}'
```

```console
curl -X POST localhost:{{LOCAL_AGENT_PORT}}/chat -d '{"message": "What is my name?"}'
```

## Ship version 2

The image has to be rebuilt, because the code changed. Give it a new tag:

```console
docker build --platform {{PLATFORM}} -t {{REGISTRY}}/{{IMAGE_NAME}}:v2 .
```

```console
docker push {{REGISTRY}}/{{IMAGE_NAME}}:v2
```

Notice that the {{CREDENTIAL}} is not in the image and not in the code. Keep
it that way. Press **Check my work**.
