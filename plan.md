# Plan: from one chapter to a course that follows Substrate releases

Status: **locked on 2026-11-28.** The decisions are listed in
[section 8](#8-decisions). One was left open on purpose: how to present the
topics that cannot be done from the page.

## Context for a reviewer

Read this first if you are new to the project. It says what the project is
for, what was decided and why, and where a mistake would cost the most.
[README.md](README.md) is what a learner is told,
[docs/design.md](docs/design.md) is how the pieces work, and
[AGENTS.md](AGENTS.md) holds the rules for a change and for a review.

### The goal

Teach Agent Substrate to someone who knows Python and nothing about
Substrate, Kubernetes, or containers, by having them build one thing on a
real cluster. The learner writes a chat agent, runs it as a Substrate actor,
and grows it chapter by chapter: memory that survives a suspend, a real
model behind a locked-down network, files on a volume, save points and
copies, and a service that runs one actor per user.

The project is meant to be offered to the Agent Substrate organization as
its tutorial. That shapes the code: it has to be small enough for one
contributor to understand and defend line by line, and it follows that
project's rules for contributions made with AI.

### What the learner gets

One local web page with four parts: the lesson, an editor for their files, a
console, and an AI tutor. Each step explains one idea, asks for one small
thing, and has a check. The page runs on the learner's own machine and talks
to a real cluster: a local one the tutorial creates with kind, a GKE cluster
it creates in the learner's Google Cloud project, or one the learner
brought.

### Decisions that shape the code

| Decision | Why |
|---|---|
| A real cluster, never a simulation | The learner should meet Substrate's real behaviour and real errors. It also means the tutorial inherits every fault a real cluster can have |
| One Substrate release per checkout, pinned in `tutor/config.py` | Lessons, checks, and the tutor's reference are written for exactly one release. Nothing has to hold for two |
| Every behaviour a lesson teaches is confirmed on a cluster first | Substrate's documents are sometimes wrong, and a lesson that is wrong costs the learner an evening |
| Plain code decides whether a step is done. The tutor never does | A model's judgement is not repeatable. The course must also work with the tutor turned off |
| The tutor is told only what it needs, per chapter, and is grounded in evidence | It repeats what its reference says, also when the reference is wrong or unclear. It once told a learner to change a correct line for that reason |
| The console is an allowlist, not a shell | It keeps a learner on the path and prevents accidents. It is not a security boundary: the editor already lets the learner run their own code |
| A check that runs the learner's program gives it a stand-in for what it talks to | A check must never send a message to a real actor or change the real cluster |
| The runner listens on this machine only, checks `Host` and `Origin`, and needs a session header | The page can run commands and write files as the learner. Nothing else on the machine or the network may |
| Credentials are removed from what the tutor is sent and what the console shows. Machine-specific values live in a git-ignored `.env` | The repository is public, and the tutor is an outside service |
| Gemini by default, through the learner's Google Cloud sign-in or an API key. Any OpenAI-compatible service also works for the tutor | No key has to be created to start, and nobody is tied to one provider for the tutor |
| Python, FastAPI, and a page of plain HTML, CSS, and JavaScript with no build step | The audience reads Python. No build step means nothing to install beyond a virtual environment |
| Every change works on a local cluster and on GKE | Both are offered to the learner. They differ in nodes, registry, speed, and what Docker can tell |
| The tutorial changes only a cluster it created, and only when the learner asks | A learner's own cluster is read, never changed. Restarting a broken pod needs a click and a confirmation |
| The framework stays small. A convention before a feature, plain code before a dependency | Upstream requires the contributor to understand every line |

The decisions about how the course grows are in [section 8](#8-decisions).

### How it is verified

- **Unit tests** need no cluster. CI runs them on Python 3.11 and 3.13.
- **A walk**, `tests/e2e/walk.py`, does every chapter the way a learner
  would, through the page's own API, on a real cluster with the real model.
  It is run by hand.
- **A real browser** for changes to the page, because the unit tests do not
  run the page's script.
- **GKE** by creating a cluster through the tutorial's own setup and
  deleting it afterwards. It costs money, so it is done on request.

What has and has not been verified is listed under "Status" in the README
and under [Known gaps](#known-gaps) below. Those lists are meant to be
complete. A gap that is missing from them is a finding.

### Where a mistake costs the most

- **Code that changes or deletes something**: `tutor/health.py` restarts
  pods, `tutor/setup/` creates and deletes clusters and cloud resources,
  `tutor/runner.py` runs the console's commands, and
  `tests/e2e/walk.py --reset` deletes a learner's actors and files.
- **Checks.** One that passes too early teaches nothing. One that fails for
  a reason that is not the learner's work stops them.
- **The tutor's reference texts**, `lessons/*/reference.md`. A sentence that
  can be read two ways becomes wrong advice.
- **The guards on the runner's routes**, and the redaction of credentials.
- **Lesson text against the cluster.** A command or an output that a lesson
  shows must be what the pinned release really does.

### History in short

- 2026-11-22 and 23: the first chapter, the page, the tutor, and cluster
  setup for kind and GKE. Tagged `v0.1.0` on 2026-11-28.
- 2026-11-28: this plan was written and locked. The repository became
  public. The one chapter was split in two, and the course map was added.
- 2026-11-29: three more chapters in the Build track.
- 2026-12-04 to 06: fixes from the project owner's own run through the
  course, listed under
  [Added outside the numbered work](#added-outside-the-numbered-work).

The code was reviewed independently four times: after the first chapter,
after the split and the course map, after the three new chapters, and as a
whole on 2026-12-06. The findings were fixed each time. The fixes for the
last review have not been reviewed themselves.

## Progress

- The state before this plan is tagged `v0.1.0`.
- Phase 2 is done: the course file, per-chapter progress and checks, the
  split into "Your first actor" and "A real model", the course map, and the
  chapter fields with a tutor reference per chapter.
- Phase 1 is half done. The repository is public. The proposal issue in
  the Substrate repository is not opened yet. See [section 7](#7-phases).
- Phase 4 is done, ahead of phase 3: the chapters "State that lasts", "Save
  points and copies", and "A front door for many users" exist. Each was
  walked end to end on a local cluster, and all five chapters were walked
  on GKE on 2026-12-06.
- Phase 3 has not started. Until it has, the chapters must be done in
  order: there is no "Prepare this chapter", the chapters share one
  workspace, and the walks do not run in CI. The chapters already use their
  own actor and template names. The project owner put phase 3 on hold on
  2026-11-29. See [Open questions for phase 3](#open-questions-for-phase-3).
- Phases 5 and 6 have not started.

### Added outside the numbered work

These came from the project owner's own run through the course in late
November and early December 2026. None is an item in
[section 6](#6-framework-work-in-order), and none changes a decision.

- **The console shows what a background program prints.** Output that the
  agent, a proxy, or the front door prints after it started appears in the
  console, and a program that ends on its own is announced.
- **The tutor is sent whole files with line numbers.** Before, a file over
  6,000 characters lost its middle, and the tutor guessed line numbers.
- **The tutorial watches the cluster.** It reports a node or one of
  Substrate's pods that stays unready, in the page, in failed checks, and to
  the tutor, and offers to restart it on a cluster the tutorial created.
  The reason is in Substrate v1.0.1: the router's Envoy container has a
  readiness check and no liveness check, so nothing restarts it when it
  stays unready, for example after a laptop slept. Tried on a local cluster
  and on GKE.
- **Step 4 of "State that lasts" checks the snapshot setting**, after the
  tutor wrongly told a learner to change it.
- **A rule for both kinds of cluster** in [AGENTS.md](AGENTS.md): every
  change must work on a local cluster and on GKE.
- **Fixes from an independent code review** on 2026-12-06, which filed 27
  issues. The most serious: a GKE teardown deleted an image repository that
  every cluster in a region shared; a failed setup of a brought cluster
  could leave the tutorial free to restart pods on it; a local setup could
  install onto a GKE cluster; the console's curl rule could be bypassed;
  and credentials could reach the tutor and the learner's programs. Each
  GKE cluster now has a repository of its own.

### Known gaps

- **Nothing was walked on a local cluster after the review's fixes.** All
  five chapters were walked on GKE with them, on 2026-12-06, on a cluster
  the tutorial created and deleted. The changed setup for a local cluster
  and for a brought cluster has not run for real.
- **A walk needs the lessons' fixed ports to be free.** They are not while
  another copy of the tutorial has proxies open on the same machine, or
  while another program listens on one of them.
- **The lessons use fixed ports on the learner's machine**: 8000 to 8009
  for actor proxies, 8090 for the front door, and 8100 and up for the front
  door's actors. Settings can change only the agent's own port. A learner
  whose machine already uses one of the others is stuck.
- **A program that listens on every address of the machine hides from the
  port test.** On macOS the console's test whether a port is taken reports
  it free when another program listens on that port on all addresses. A
  proxy then opens next to it and takes the local requests.
- **One command in the lessons can print the wrong image.** `docker inspect
  --format '{{index .RepoDigests 0}}'` prints the first registry Docker
  knows the image under. On a machine that pushed the same image to a local
  registry and to GKE, that can be the other registry. The check then names
  the right image. The command was left as it is.
- **Fix for a stopped local cluster or registry** is covered only by unit
  tests with a stand-in for Docker.
- **A learner who followed the tutor's wrong advice** has a version 4
  template that saves only volumes. Their progress is kept. The new check
  fails for them until the template is created again as it came.

### Open questions for phase 3

A design for phase 3 was discussed on 2026-11-29 and not confirmed. It adds
one thing to [Starting points](#starting-points): when a chapter is opened,
the tutorial compares the cluster and the files with what the chapter needs,
and lists what is missing and what is in the way before it offers to prepare
or reset. Four questions were left unanswered:

1. Which files a prepared chapter starts with: the learner's own from the
   chapter before, when they finished it, or always the solutions.
2. What "Reset this chapter" does to the learner's files: back them up and
   start fresh, delete them, or keep them.
3. Who sets up the Google Cloud side of CI: the identity federation and the
   service account for Vertex AI.
4. When the chapter walks run in CI: on pull requests and main, on main and
   by hand, or by hand only.

## 1. Where we started

This section describes the tutorial at `v0.1.0`, before any of this plan was
built.

The tutorial has one chapter, `lessons/beginner`: 14 steps and a closing
summary page, about an hour and a half to two hours. The learner builds a
chat agent in Python and runs it on Substrate, one private copy per user.

Everything is pinned to one Substrate release, v1.0.1:

- `SUBSTRATE_VERSION` in `tutor/config.py` is the pin.
- Cluster setup installs that release, and builds `kubectl ate` from it.
- The lesson text, the checks in `tutor/checks/beginner.py`, and the tutor's
  reference in `tutor/ai/prompts.py` are written against it.
- `tests/e2e/walk.py` walks the whole chapter through the page's API on a
  real cluster. It is run by hand. CI runs only the unit tests.

Terms used below:

| Term | Meaning |
|---|---|
| Step | One lesson with an exercise and a check |
| Page | A lesson to read, with no check, such as a chapter's summary |
| Chapter | A short, ordered set of steps on one theme |
| Track | A group of chapters for one kind of goal |
| Starting point | The files and cluster objects a chapter expects to exist when it begins |
| Walk | A script that does a chapter the way a learner would and presses every check |
| Pin | The Substrate release the tutorial installs and is written for |

## 2. Goals

1. **More to learn, in small pieces.** Add the Substrate features the first
   chapter does not reach, without growing one long tutorial.
2. **Easy to continue, easy to see.** A learner always knows what exists,
   what they have done, and what to do next.
3. **Any chapter can be started on its own.** Finishing an earlier chapter
   is recommended, never required.
4. **The course follows Substrate releases.** When v1.1 or v1.2 ships, the
   whole tutorial can be moved to it with a known amount of work, and a
   "What's new in v1.x" chapter is added for people who already know the
   previous release.
5. **A newcomer needs only the current course.** Someone who starts on
   Substrate v1.2 installs v1.2 and takes the course as it is. They never
   need material written for v1.0 or v1.1, and never need the "What's new"
   chapters.

Constraints:

- The course is for Python developers. The learner does not need to know
  Go, Kubernetes, or containers.
- Every exercise runs from the page: the editor, the console's allowed
  commands, and a browser.
- Every chapter works on a local cluster and on GKE.
- From the second chapter on, the course needs access to Gemini.
- Checks are plain code. The tutor explains and never grades.
- The framework stays small. Upstream requires the contributor to understand
  and defend every line, so each addition has to earn its place.

## 3. The chapters

The list comes from a survey of the Substrate v1.0.1 documentation. A
chapter is 5 to 8 steps on one theme, about 30 to 45 minutes, and ends with
its own summary page. "Your first actor" keeps its ten existing steps.

The Build track grows one chat agent from chapter to chapter. A chapter in
another track may use a small helper program when that shows a feature more
clearly. Wherever the chat agent appears after "A real model", it is the
version that calls the model.

| Track | Chapter | Level | What the learner does | Substrate features |
|---|---|---|---|---|
| Build | Your first actor | Beginner | Today's steps 1–10 | Atespace, template, worker pool, actor, proxy, suspend and resume |
| Build | A real model | Beginner | Today's steps 11–14 | Egress policy, trust bundle, credential injection |
| Build | State that lasts | Intermediate | Keeps notes in a file. Compares what each kind of snapshot keeps. Moves an actor to a new version without losing its data | `preferredFidelity`, `durableDir` volumes, `update actor --template` |
| Build | Save points and copies | Intermediate | Tags a conversation, starts new users from it, reverts a bad turn, crashes an actor and recovers it | Tags, `create actor --tag`, `revert actor`, crash state, `actorMetadata` |
| Build | A front door for many users | Advanced | Writes a Python service that creates an actor per user and suspends the idle ones | Actor lifecycle driven by a program, `suspend --mode` |
| Operate | When the pool is full | Advanced | Sizes workers, adds a second pool, watches a request wait for room, handles a worker shutting down | Pool capacity, `workerSelector`, request parking, eviction |
| Operate | See what is happening | Intermediate | Reads lifecycle logs, follows one request as a trace, reads wake-up and crash metrics | `logs --source`, `--trace`, metrics |
| Secure | Network rules in depth | Advanced | Wildcards, ports, WebSockets, reading a denial, and a signed actor identity in place of a secret | `http`, `https`, and `tlsPassthrough` rules, `actorJwt` |
| Secure | Who may do what | Intermediate | Creates a second identity, grants it a role in one atespace, and sees a denial | Token files, access policies, roles |
| What's new | What's new in v1.x | Intermediate | One per Substrate minor release, for people who know the release before it. Optional. See [section 5](#5-following-substrate-releases) | Whatever the release adds |

The first three new chapters to build are State that lasts, Save points and
copies, and A front door for many users. The levels are provisional.

Facts from the survey that shape the list:

- **Substrate never suspends an actor on its own.** The caller does. That
  makes the front door chapter the place where the most important missing
  idea is taught.
- **There is no Python SDK and no REST API.** The front door drives
  `kubectl ate` from Python, and the lesson says plainly that a production
  service would call the API directly. Calling the router directly needs a
  client certificate and a change to the install.
- **On the default install every caller is a global owner.** "Who may do
  what" has to create a second identity before any denial is visible.
- **The bundled tracing and metrics tools exist only on a local cluster.**
  Every chapter must also work on GKE, so "See what is happening" needs a
  design that works on both. That is unsolved, and belongs to the second
  group of chapters.

### Topics outside the page: to be decided

These cannot be done from the page on a default install. How the course
presents them is **not decided**. It will be discussed after the chapters
above are finished.

| Topic | Why it is not hands-on today |
|---|---|
| External (CSI) volumes | Preview gate, plus a storage driver set up for Substrate |
| microVM worker pools | Need a machine with KVM |
| Identity federation | Needs a public host name and an outside party to trust it |
| Install and database | Operator work that needs the installer |
| `env`, `always-on-agent`, `claude-managed-agents` | Sibling repositories. `env` is alpha and needs install changes. The other two are larger integrations built for GKE |

Some of these would become possible if the tutorial redeployed Substrate
with a preview gate on a cluster it created. That is not part of this plan.
It will be looked at again when a chapter needs it.

## 4. How the page presents the course

### The course map

The tutorial opens on the map every time. It shows the tracks as rows and
the chapters as cards. A card shows:

- the title and one line on what the learner builds,
- the level, the time, and the number of steps,
- progress: not started, "3 of 6", or done,
- what the chapter starts from,
- whether it can start now, and why not if it cannot,
- a badge when a Substrate release added or changed the chapter.

A **Continue** button resumes the chapter in progress. Each chapter's
summary page links to the chapters that follow it.

For someone who has not started, the map points at "Your first actor" as
the place to begin. The "What's new" track comes last and is labelled as
being for people who know an earlier release. No chapter in another track
starts from a "What's new" chapter.

### One chapter on screen

Inside a chapter the page works as it does today. The step menu and the
progress bar cover only that chapter. A link in the top bar goes back to the
map.

### Starting points

This is what lets a chapter be started on its own while the course still
builds one application.

- Each chapter declares what it expects: files in the workspace, images,
  templates, pools, actors, policies. After "A real model" that includes
  the model setup: the Secret, the grant, and the egress policy.
- **Prepare this chapter** builds that state from the solutions of earlier
  chapters. It is the walk's logic, run by the tutorial.
- **Reset this chapter** removes what the chapter created, so it can be
  done again.

It is the largest piece of new framework work in this plan. It also pays
for itself in testing, because each chapter's walk can then start from a
prepared state.

### Separation between chapters

- Each chapter has its own folder under `workspace/`, seeded from the
  chapter it starts from.
- Each chapter uses its own actor and template names, so redoing one
  chapter cannot fail another chapter's checks.

### What a chapter declares

`chapter.yaml` gains a few fields. They drive the map, the starting point,
and the release work in section 5.

| Field | Meaning |
|---|---|
| `track`, `level`, `summary`, `minutes` | What the card shows |
| `starts_from` | The chapter whose end state this one begins with |
| `needs` | What must be true before it can start, such as model access |
| `since` | The first Substrate minor release the chapter works with |
| `verified` | The Substrate release its walk last passed on, locally and on GKE, with the real model |
| `revision` | A number raised when the content changes in a way a learner would notice |
| `uses` | The Substrate commands and manifest fields the chapter teaches |

### The tutor's reference

The tutor is sent a short reference of commands and fields, today one
hand-written block for the whole course. It becomes one small reference per
chapter, sent only for that chapter. That keeps the prompt short as chapters
are added, and gives each release update a clear list of texts to revise.

## 5. Following Substrate releases

### The course is always complete for the current release

This rule comes first, and the rest of the section follows from it.

- The regular chapters are written as if only the current release exists.
  They do not say what changed, or when.
- Everything a release adds is taught in the regular chapter where it
  belongs. A "What's new" chapter never holds the only lesson on a feature.
- A first-time learner gets a fresh install of the pinned release. Nothing
  is installed at an older release and then upgraded.
- The "What's new" chapters are an extra for people who already know an
  earlier release. Nobody has to take them, in any order, to follow the
  course.

### One release at a time

- A checkout of the tutorial supports exactly one Substrate release, the
  pin. `main` follows the newest release.
- When the pin moves to a new minor release, the previous state is kept on
  a branch named after it, such as `substrate-1.0`. A learner whose cluster
  must stay on the older release uses that branch.
- Lesson text is not written for two releases at once. There are no
  version switches inside lessons.
- A patch release, such as v1.0.2, moves the pin and reruns the walks. It
  gets no "What's new" chapter.
- There is no deadline for following a release. The update is done on a
  best-effort basis, and the page and the README always say which release
  the tutorial is for.

### What makes an update cheap

Moving to a new release is cheap only if breakage shows itself. Three
things do that:

1. **A walk for every chapter.** A walk fails where a command, a field, or
   an output changed.
2. **Walks in CI on a local cluster, with the real model.** A CI job
   creates a local cluster, installs the pinned release, prepares each
   chapter, and walks it. The agent and the tutor's model access are real,
   so the checks that depend on a model answer are exercised. This also
   gives the first full runs on Linux.
3. **A release comparison.** A script compares two Substrate tags and
   lists what a tutorial author needs to look at: changed guides and
   reference pages, added or removed `kubectl ate` commands and flags,
   changed API fields, and changed install defaults. Joined with each
   chapter's `uses` list, it names the chapters a change touches.

How CI reaches the model:

- CI signs in to Google Cloud without a stored key, through identity
  federation between GitHub and Google Cloud, and uses Vertex AI.
- The Google Cloud project is named only in the repository's CI settings,
  never in a file in the repository.
- GitHub does not give credentials to a pull request that comes from a
  fork. For those, the walks still run, and the checks that need a model
  answer are reported as skipped. A maintainer starts the full run after
  reading the change.
- Checks never depend on the wording of a model answer, only on whether a
  real answer came back. That keeps the walks repeatable.

GKE walks are automated too, as a CI job that a maintainer starts, and that
runs for every release. The job creates a GKE cluster through the tutorial's
own setup, walks every chapter with the real model, and deletes the cluster.
It does not run on every change, because each run takes long and costs
money.

### The update procedure

For each new minor release:

1. Run the release comparison against the current pin. Read the release
   notes.
2. Sort every change into one of four kinds:
   - it breaks a chapter,
   - it changes what a chapter should say,
   - it adds something teachable from the page,
   - it is not hands-on.
3. Move the pin on a branch. Create a fresh local cluster. Run every walk.
4. Fix the lessons, checks, and per-chapter tutor references until the
   walks pass.
5. Teach each new capability in the regular chapter where it belongs, or in
   a new chapter. After this step the course is complete for the new
   release on its own.
6. Write "What's new in v1.x" from the same material, for people who know
   the previous release.
7. Run the GKE job, which walks every chapter on GKE.
8. Upgrade a cluster from the previous release in place, locally and on
   GKE, and walk a chapter on it.
9. Raise `verified` on every chapter, and `revision` on the ones whose
   content changed.
10. Keep the old state on its `substrate-1.x` branch, and merge.

### "What's new in v1.x"

One hands-on chapter per minor release, in its own track.

- **For whom:** someone who knows the previous release, from this course or
  from using Substrate.
- **Shape:** four to seven short exercises, each on one new capability,
  then a summary page that lists every other notable change with a link to
  the release notes.
- **Starting point:** prepared automatically, so it needs no earlier
  chapter.
- **Optional:** it is never a prerequisite, and a newcomer can ignore the
  whole track.
- **Links into the course:** each exercise names the regular chapter that
  teaches the feature in full. Those chapters get a "New" or "Updated"
  badge on the map.
- **Lifetime:** every "What's new" chapter stays on the map while its walk
  passes on the current pin. Someone coming from v1.0 can then catch up
  release by release if they want to. If a later release removes what a
  chapter shows, it is retired with a note.

### A learner's cluster after an update

This concerns only a learner who already has a cluster from an earlier
version of the tutorial. A first-time learner gets a fresh install of the
pinned release and is not affected.

- The tutorial compares the cluster's Substrate version with the pin and
  says so when they differ.
- For a cluster the tutorial created, local or GKE, it upgrades the cluster
  in place from the page, following Substrate's upgrade guide. The
  learner's actors are kept.
- Substrate supports upgrading to a later patch or to the next minor
  release, not further. A cluster that is more than one minor release
  behind is upgraded one release at a time, or replaced, with starting
  points rebuilding the learner's state.
- For a cluster the learner brought, the tutorial only reports the
  difference.
- The upgrade can be the first exercise of a "What's new" chapter.

### A learner's progress after an update

Progress is recorded per chapter and step, together with the chapter's
`revision`. When a chapter changes after the learner finished it, the map
says "updated since you finished it". It does not erase the progress.

## 6. Framework work, in order

Sizes are rough: S is a day or two, M is several days, L is a week or more.

| # | Work | Size | Needed for |
|---|---|---|---|
| 1 | Several chapters: a course file, per-chapter progress, per-chapter checks | M | Everything |
| 2 | Split today's chapter in two at its part boundary | S | Chapter size |
| 3 | The course map | M | Visibility |
| 4 | Chapter fields and per-chapter tutor reference | S | Map, releases |
| 5 | Per-chapter workspace folders and names | M | Independence |
| 6 | Starting points: prepare and reset | L | Independence, testing |
| 7 | Keyless sign-in from CI to Google Cloud, and model checks that can be skipped | S | CI walks |
| 8 | A walk per chapter, run in CI on a local cluster with the real model | M | Releases, Linux |
| 9 | Release comparison script | M | Releases |
| 10 | Cluster version check, and the "updated" badges | S | Releases |
| 11 | In-place upgrade of clusters the tutorial created, local and GKE | L | Releases |
| 12 | Console: save a command's output to a file | S | "Who may do what" |
| 13 | The GKE walk as a CI job that a maintainer starts | M | Releases |

## 7. Phases

1. **Propose upstream.** Make the repository public,
   after confirming that nothing private is in its history. Open the
   proposal issue in the Substrate repository with the finished beginner
   chapter and this plan. Under the project's AI policy the contributor
   writes the issue and answers reviewers personally.
2. **Make room for chapters:** items 1 to 4. The course map exists with the
   two chapters made from today's one.
3. **Make chapters independent:** items 5 to 8.
4. **First new chapters:** State that lasts, Save points and copies, A front
   door for many users.
5. **Second group:** When the pool is full, Who may do what, Network rules
   in depth, See what is happening. Item 12 comes with "Who may do what".
6. **Release tooling:** items 9 to 11 and 13, then the update procedure on
   the next Substrate release. That produces the first "What's new"
   chapter.

Maintainers may ask for a different shape in response to the proposal.
Phases 2 to 6 are revisited then.

### Risks

- **Framework growth.** Starting points, the map, and the in-place upgrade
  add code the contributor must be able to defend upstream. Each should be
  built in the smallest form that works.
- **Maintenance grows with every chapter.** The CI walks are what keep it
  bounded. Chapters should not be added faster than walks.
- **GKE for every chapter is a standing cost.** Each release needs a paid
  GKE walk of every chapter. "See what is happening" has no design yet that
  works on GKE.
- **The course depends on Gemini.** A learner without model access can do
  only the first chapter. A change in the model service can break chapters
  that have nothing to do with models.
- **CI depends on Google Cloud.** Every full run needs working credentials
  and costs a little. An outage or a quota limit at the model service fails
  the walks for reasons unrelated to the change being tested.
- **Fork pull requests get a partial run.** Their model checks are skipped
  until a maintainer starts the full run.
- **If the tutorial moves to the Substrate organization, CI needs that
  organization's own Google Cloud project.**
- **Upgrading in place is the riskiest release work.** It has to work on
  two kinds of cluster, and Substrate's supported upgrade paths are narrow.
- **The documentation is not always right.** The survey found places where
  Substrate's documents disagree with each other, for example on how a dead
  sandbox is reported. Every behaviour a chapter teaches has to be confirmed
  on a cluster before the lesson is written.
- **No SDK.** If Substrate ships a Python client, the front door chapter
  should be rewritten around it.

## 8. Decisions

Answered and confirmed by the project owner on 2026-11-28.

| # | Question | Decision |
|---|---|---|
| 1 | Who the course is for beyond beginners | Python developers. Operator topics only where the page can do them |
| 2 | Split today's chapter | Yes, in two: "Your first actor" (steps 1–10) and "A real model" (steps 11–14) |
| 3 | Size of a chapter | 5 to 8 steps, about 30 to 45 minutes |
| 4 | One application or several | The chat agent in the Build track. Other tracks may use a small helper program |
| 5 | First chapters to build | State that lasts, Save points and copies, A front door for many users |
| 6 | How the front door talks to Substrate | It runs `kubectl ate` from Python |
| 7 | Redeploying a cluster to enable a feature | Not yet. Revisit when a chapter needs it |
| 8 | Model in later chapters | Always. Every later chapter builds on the agent that calls the model |
| 9 | What the learner sees first | Always the course map |
| 10 | Getting a chapter's starting state | A "Prepare this chapter" button |
| 11 | How the map groups chapters | By goal: Build, Operate, Secure, What's new, with a level on each card |
| 12 | GKE | Required. Every chapter works on a local cluster and on GKE |
| 13 | Substrate releases per checkout | One, the newest. Older ones on branches |
| 14 | A learner's older cluster | Upgrade it in place |
| 15 | Form of "What's new in v1.x" | A hands-on chapter |
| 16 | Older "What's new" chapters | Keep all that still pass |
| 17 | How soon the tutorial follows a release | Best effort, no deadline |
| 18 | Walks in CI | Yes, on a local cluster, with the real model. Changed on 2026-11-28 from a stand-in model |
| 19 | Upstream proposal | Now, with the beginner chapter and this plan |
| 20 | Topics that are not hands-on | **Open.** To be discussed after the chapters in this plan are finished |
| 21 | A first-time learner on a newer release | Takes the current course only, on a fresh install of that release. Never needs earlier releases' material or the "What's new" chapters. Added on 2026-11-28 |
| 22 | GKE walks | Automated, as a CI job that a maintainer starts and that runs for every release |
