---
title: A real model
part: A real model
summary: Replace the stand-in reply with a call to Gemini.
files: [agent.py, Dockerfile]
check: a_real_model
hints:
  - "Paste the whole block above `def think(message):`. It needs no changes."
  - "In `think()`, the line that returns the reply becomes `return ask_model(message)`. Leave the lines that add to `history` where they are."
  - "Build and push with the tag `v2` this time: `{{REGISTRY}}/{{IMAGE_NAME}}:v2`."
---
## Give the agent a brain

This chapter starts from the agent you built in "Your first actor", and
from the cluster as that chapter left it.

So far `think()` only repeats what it hears. Now it will ask a real model,
Gemini, through {{MODEL_SERVICE}}.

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

The Python for this step is written for you. There are two things to do.

1. Copy this block into `agent.py`, above `think()`. `ask_model()` sends the
   conversation so far and the new message to Gemini, and returns the reply.
   If the call fails, the reply starts with `[model error]`, so you can see
   what went wrong by chatting.

```python
import urllib.error
import urllib.request

MODEL = "{{GEMINI_MODEL}}"
# MODEL_URL can be overridden for tests. Normally it is {{MODEL_SERVICE}}.
MODEL_URL = os.environ.get(
    "MODEL_URL",
    f"{{MODEL_URL_FSTRING}}",
)
# On your own machine the {{CREDENTIAL}} comes from the environment. On Substrate
# there is none in the actor, so the agent sends the word "placeholder".
CREDENTIAL = os.environ.get("{{CREDENTIAL_ENV}}", "placeholder")


def ask_model(message):
    """Sends the conversation so far and the new message to the model. Returns its reply."""
    # Gemini wants each entry as {"role": ..., "parts": [{"text": ...}]}, and
    # calls the agent's side of the conversation "model".
    contents = [
        {"role": "user" if entry["role"] == "user" else "model", "parts": [{"text": entry["text"]}]}
        for entry in history
    ]
    # Add the new message, unless the history already ends with it.
    if not contents or contents[-1]["role"] != "user":
        contents.append({"role": "user", "parts": [{"text": message}]})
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

2. In `think()`, make the reply come from the model. Replace the stand-in
   sentence with a call to `ask_model(message)`:

```python
    return ask_model(message)
```

   Change nothing else. The agent still records the conversation in
   `history` the same way.

One line in the block matters for the rest of this chapter: `CREDENTIAL`. The
agent reads its {{CREDENTIAL}} from the environment variable
`{{CREDENTIAL_ENV}}`, and sends the word `placeholder` when that variable is
not set. The next three steps are about that placeholder.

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

## What happens to version 2

Nothing runs this image yet. Your actors still come from the first
template, which names version 1, and a template cannot be changed. In the
next step you write a second template that names version 2, and create a
new actor from it.
