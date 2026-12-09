# Agent Substrate Tutorial

An interactive, hands-on course for learning
[Agent Substrate](https://github.com/agent-substrate/substrate). You know
Python. You do not need to know Substrate, Kubernetes, or containers.

The course runs in your browser, on your own machine, against a real cluster.
Each step explains one idea, gives you one small thing to build, and checks
your work. An optional AI tutor looks at what you did and helps when you are
stuck.

![A step of the tutorial: lesson, editor, console, and tutor](docs/images/page.png)

> [!NOTE]
> This is an independent project, proposed for the Agent Substrate
> organization. It is not an official Agent Substrate project.

## What you build

A chat agent, one private copy per user, running on Substrate.

The course is a set of short chapters. The tutorial opens on a map of them,
which shows what exists, what you have done, and where to go on.

![The course map: chapters grouped by goal, with your progress](docs/images/map.png)

Five chapters exist today, in the Build track. Each one starts where the one
before it ends, and each ends with a summary page: what you learned, the
commands worth keeping, and what comes next.

| Chapter | Steps | About | What you do |
|---|---|---|---|
| **Your first actor** | 10 | an hour | Write a small Python web server that holds a conversation in memory, package it, and run it as a Substrate actor. Suspend it, watch it come back with its memory intact, and run several users' agents on one worker. |
| **A real model** | 4 | 40 minutes | Connect the agent to Gemini. Watch the call fail, because an actor has no network access by default. Open one door with an egress policy, and let Substrate's gateway add the API key so the key never enters the agent. |
| **State that lasts** | 5 | 45 minutes | Give the agent notes and a conversation that live in files on a volume. See what each kind of snapshot keeps, and move a living actor to a new version without losing its data. |
| **Save points and copies** | 5 | 45 minutes | Name a snapshot of a briefed agent and start new users from it. Go back to a save point after a bad turn, and recover actors whose worker went away. |
| **A front door for many users** | 4 | 45 minutes | Write a Python service that creates an actor for each user who shows up, suspends the idle ones, and puts everything back when it stops. |

Every chapter after the first needs access to Gemini.

More chapters are planned, and the map lists them. [plan.md](plan.md) says
what they are and how the course will follow Substrate releases.

## Start

You need macOS or Linux. Windows has not been tried. WSL2 is the place to
try it.

- Python 3.11 or later
- [Docker](https://docs.docker.com/get-docker/), with at least 4 GB of memory
  and `docker buildx`. Docker Desktop includes it. On Linux it is the
  package `docker-buildx-plugin`.
- [`kubectl`](https://kubernetes.io/docs/tasks/tools/)
- [Go](https://go.dev/doc/install), which builds Substrate's installer and
  CLI. They ask for a newer Go than you may have, and Go downloads that
  version by itself unless you switched this off with `GOTOOLCHAIN=local`.
- `git`

```sh
git clone https://github.com/ragoler/substrate-tutorial.git
cd substrate-tutorial
./start.sh
```

`start.sh` creates a Python virtual environment in `.venv`, installs the
runner's packages into it, and opens the page. The link it prints carries a
key to your copy of the tutorial, so keep it to yourself. The key stays the
same from one run to the next: after you stop and start the tutorial, the
page you have open works again as it is, and a reload brings back the
console and the tutor panel. To get a new key, delete
`.tutorial/session.json`. The first thing the page does is
help you get a cluster:

| Choice | What happens | Cost |
|---|---|---|
| On this machine | Creates a [kind](https://kind.sigs.k8s.io/) cluster inside Docker and installs Substrate from its release images. About five minutes. | Free |
| A new GKE cluster | Creates a cluster, storage, and an image repository in your Google Cloud project, and installs Substrate. About ten minutes. Also needs `gcloud` and `gke-gcloud-auth-plugin`. | Billed to you until you delete it |
| A cluster I already have | Uses one of your kubectl contexts. The cluster must already run Substrate. Use one made for trying things out. | Yours |

The tutorial keeps its own kubeconfig. It never changes yours.

A GKE cluster is real money. Setup creates two c3-standard-4 machines, a
500 GB disk for Substrate's database, two storage buckets, and an image
repository, all in one zone. They are billed for as long as they exist, also
on days you do not open the tutorial, and the course map reminds you of that
every time. [Google's calculator](https://cloud.google.com/products/calculator)
says what they cost. Before you start:

- The project needs billing switched on. Setup checks this first.
- Your account needs the Owner role in the project, or an equal set of
  permissions: setup creates a cluster, buckets, a repository, service
  accounts, and permissions for them.
- Choose a name no cluster in the project has. Setup refuses a name that is
  taken, because it would otherwise install onto that cluster, and deleting
  the tutorial's cluster would later delete it.

The tutorial also watches the cluster. If one of Substrate's own parts stops
working, for example after your laptop slept for a few days, the cluster's
name at the top of the page turns red and the console says so. Click the
name to see what is wrong in plain words. For a cluster the tutorial created,
**Fix it** restarts what is broken. For a cluster you brought, it only tells
you what it found.

## The AI tutor

When you press **Check my work**, plain code decides whether the step is
done. The tutor then reads the check results, your files, your recent console
commands, and the state of your cluster, and tells you what to look at next.
You can also ask it questions. Every command you run in the console ends
with an **Explain this** link, which asks the tutor what the command and its
output mean. The tutor sees your files with their line numbers, so it can
point at a line. The tutor panel keeps the whole session, so you can scroll
back to earlier steps.

The tutor is optional. Without a model you still get the checks and the
hints the lesson authors wrote. **Settings** also lets you point the tutor at
any service with an OpenAI-compatible API, such as a local model.

**Settings** is also where you change the port your agent uses when it runs
on your own machine, 8080 unless you say otherwise. Change it if another
program already has that port.

The lessons use a few more ports on your machine, and these cannot be
changed yet: 8000 to 8009 for the connections to your actors, 8090 for the
front door you write in the last chapter, and 8100 and up for the actors it
creates. If another program uses one of them, stop it while you do the
course.

A program you start in the console, such as your agent, keeps running. It
is listed above the console with a stop button, and what it prints from then
on appears in the console.

What the tutor is sent stays between your machine and the model you chose.
Your model credential is removed from everything sent to it.

## Reaching Gemini

The tutor, and later your own agent, use Gemini. There are two ways to reach
it, and you choose one under **Settings** or in a `.env` file:

- **Vertex AI, with your Google Cloud credentials.** No key to create. Sign
  in once with `gcloud auth application-default login` and name your project.
  The access tokens this uses last an hour. The tutorial renews them for
  you, also the one your agent uses on the cluster. That one is stored on
  the cluster in a Secret, and it is not limited to Gemini: while it works,
  it can do whatever your account can do in Google Cloud. Anyone who can
  read Secrets on the cluster can use it, so do the model chapters on a
  cluster you do not share.
- **A Gemini API key** from
  [aistudio.google.com/apikey](https://aistudio.google.com/apikey).

To use a `.env` file, copy the example and fill it in:

```sh
cp .env.example .env
```

```sh
GOOGLE_GENAI_USE_VERTEXAI=true
GOOGLE_CLOUD_PROJECT=my-project-123
```

git ignores `.env`, so your project ID and keys stay on your machine. The
lessons adapt to your choice: the code you write, the host you allow, and
the header the gateway fills in all match the service you use.

## Where things are

| Path | What it holds |
|---|---|
| `workspace/` | Your files: `agent.py`, the Dockerfile, the YAML you write, and later `frontdoor.py`. |
| `.tutorial/` | The tutorial's state: the Substrate release it installed from, the `kubectl ate` binary, its kubeconfig, your settings and progress, and your model credential. Only you can read it. |
| `.env` | Your own settings, such as your Google Cloud project. Optional. |
| `lessons/` | The course: one folder per chapter, with its text, starter files, and solutions. |
| `tutor/` | The runner behind the page. |

git ignores `workspace/`, `.tutorial/`, and `.env`.

## Cleaning up

Open the cluster menu at the top of the page and choose **Delete this
cluster**. For a local cluster that removes the kind cluster and its
registry. For a GKE cluster it deletes the cluster, its storage buckets, its
own image repository, and the disks the cluster's volumes used. It keeps the
service accounts and dashboards that other Substrate clusters in the same
project share. A cluster set up by an earlier version of the tutorial pushed
its images to a repository named `substrate-tutorial` that every cluster in
the region shared. That repository is kept, because another cluster may use
it, and the page prints the command that deletes it.

To start the course over, delete the cluster as above and set one up again,
then delete `workspace/`, `.tutorial/progress.json`, and
`.tutorial/tutor-memory.json`. Deleting only the files is not enough: the
actors, templates, and worker pool from your first run are still on the
cluster, so commands fail with "already exists" and some checks pass before
you did the step. On a cluster you brought, delete those yourself: the
`tutorial` atespace with what is in it, the namespaces `tutorial-workers`
and `tutorial-secrets`, and the entry you added to the ConfigMap
`k8s-credential-provider-namespace-policy` in `ate-system`.

## Status

The five chapters are complete, and written for Substrate v1.0.1.

What was run, and when:

- **On a local kind cluster**, each chapter was walked end to end, with
  Gemini reached through Vertex AI for both the tutor and the agent. That
  was in late November 2026.
- **On GKE**, all five chapters were walked on 2026-12-06, after the fixes
  described below, on a cluster the tutorial created for the purpose and
  deleted afterwards, with Gemini reached through Vertex AI. Every step
  passed. Setup gave the cluster an image repository of its own, and
  teardown deleted the cluster, that repository, its buckets, and its disk,
  and left another cluster in the same project alone. An independent code
  review had walked all five chapters on GKE earlier the same day.
- **The watch on the cluster and Fix it** were tried on both kinds of
  cluster. On a GKE cluster the router was made unready the way it once
  became on a laptop that slept. The page reported it, the tutor named it,
  and Fix restarted it. On a local cluster the same was done with a stand-in
  pod.

That review filed 27 issues, and they were fixed afterwards. The fixes come
with unit tests, among them the review's own, and the fixes to the page were
tried in a browser against canned answers. The walk on GKE above ran with
the fixes. Nothing was walked on a local cluster after them.

Not verified yet:

- A walk on a local cluster after the fixes of December 2026.
- The changed setup for a local cluster, and for a cluster you bring.
- Starting a stopped local cluster or its registry with **Fix it**. The
  unit tests cover it with a stand-in for Docker.
- The Gemini API key path with a real key.
- A full run of the course on Linux by this project. Every run of ours was
  on macOS.

## Working on the tutorial

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The tests need no cluster. To walk every chapter against a real one, start
the tutorial, finish cluster setup in the page, and run:

```sh
TUTORIAL_URL="<the link start.sh printed>" .venv/bin/python tests/e2e/walk.py
```

`--chapter ID` walks one chapter, starting from what the chapters before it
left on the cluster. `--reset` first deletes what an earlier walk created.

[docs/design.md](docs/design.md) explains how the pieces fit, the lesson
format, and how to add a step, a page, or a chapter. [AGENTS.md](AGENTS.md)
holds the instructions for coding agents that work in this repository.

## License

Apache 2.0. See [LICENSE](LICENSE). The page's editor is
[CodeMirror 5](tutor/static/vendor/codemirror/README.md), MIT licensed.
