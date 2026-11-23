# Agent Substrate Tutorial

An interactive, hands-on course for learning
[Agent Substrate](https://github.com/agent-substrate/substrate). You know
Python. You do not need to know Substrate, Kubernetes, or containers.

The course runs in your browser, on your own machine, against a real cluster.
Each step explains one idea, gives you one small thing to build, and checks
your work. An optional AI tutor looks at what you did and helps when you are
stuck.

![The tutorial page: lesson, editor, console, and tutor](docs/images/page.png)

> [!NOTE]
> This is an independent project, proposed for the Agent Substrate
> organization. It is not an official Agent Substrate project.

## What you build

A chat agent, one private copy per user, running on Substrate.

The beginner chapter has 14 steps in two parts.

**Basics.** You write a small Python web server that holds a conversation in
memory, package it, and run it as a Substrate actor. You suspend it, watch it
come back with its memory intact, and run several users' agents on one
worker.

**A real model.** You connect the agent to Gemini. You watch the call fail,
because an actor has no network access by default. You open one door with an
egress policy, and let Substrate's gateway add the API key so the key never
enters the agent.

## Start

You need:

- Python 3.11 or later
- [Docker](https://docs.docker.com/get-docker/), with at least 4 GB of memory
- [`kubectl`](https://kubernetes.io/docs/tasks/tools/)
- [Go](https://go.dev/doc/install), which builds Substrate's installer and CLI
- `git`

```sh
git clone https://github.com/ragoler/substrate-tutorial.git
cd substrate-tutorial
./start.sh
```

`start.sh` creates a Python virtual environment in `.venv`, installs the
runner's packages into it, and opens the page. The first thing the page does
is help you get a cluster:

| Choice | What happens | Cost |
|---|---|---|
| On this machine | Creates a [kind](https://kind.sigs.k8s.io/) cluster inside Docker and installs Substrate from its release images. About five minutes. | Free |
| A new GKE cluster | Creates a cluster, storage, and an image repository in your Google Cloud project, and installs Substrate. About 20 minutes. Also needs `gcloud` and `gke-gcloud-auth-plugin`. | Billed to you until you delete it |
| A cluster I already have | Uses one of your kubectl contexts. The cluster must already run Substrate. | Yours |

The tutorial keeps its own kubeconfig. It never changes yours.

## The AI tutor

When you press **Check my work**, plain code decides whether the step is
done. The tutor then reads the check results, your files, your recent console
commands, and the state of your cluster, and tells you what to look at next.
You can also ask it questions.

The tutor uses Gemini by default. Paste a
[Gemini API key](https://aistudio.google.com/apikey) under **Settings**. The
same key powers your own agent later in the course. Settings also lets you
use Vertex AI, any service with an OpenAI-compatible API, such as a local
model, or no model at all. Without a model you still get the checks and the
hints the lesson authors wrote.

What the tutor is sent stays between your machine and the model you chose.
Your API key is removed from everything sent to it.

## Where things are

| Path | What it holds |
|---|---|
| `workspace/` | Your files: `agent.py`, the Dockerfile, and the YAML you write. |
| `.tutorial/` | The tutorial's state: the Substrate release it installed from, the `kubectl ate` binary, its kubeconfig, your settings and progress, and your API key. |
| `lessons/` | The course text, starter files, and solutions. |
| `tutor/` | The runner behind the page. |

Both `workspace/` and `.tutorial/` are ignored by git.

## Cleaning up

Open the cluster menu at the top of the page and choose **Delete this
cluster**. For a local cluster that removes the kind cluster and its
registry. For a GKE cluster it deletes the cluster, its storage buckets, and
the image repository.

To start the course over on the same cluster, delete `workspace/` and
`.tutorial/progress.json`.

## Status

The beginner chapter is complete. It is written and tested against Substrate
v1.0.1 on a local kind cluster.

Not verified yet: creating a GKE cluster from the page, and answers from the
real Gemini API, both in the tutor and in the learner's agent.

## Working on the tutorial

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The tests need no cluster. To walk the whole chapter against a real one,
start the tutorial, finish cluster setup in the page, and run:

```sh
.venv/bin/python tests/e2e/walk.py "<the link start.sh printed>"
```

[docs/design.md](docs/design.md) explains how the pieces fit, the lesson
format, and how to add a step.

## License

Apache 2.0. See [LICENSE](LICENSE). The page's editor is
[CodeMirror 5](tutor/static/vendor/codemirror/README.md), MIT licensed.
