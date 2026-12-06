# AGENTS.md

Instructions for coding agents that work in this repository. What the person
you work for asks in the conversation overrides anything here.

## Project overview

This is an interactive tutorial for
[Agent Substrate](https://github.com/agent-substrate/substrate). A learner
who knows Python runs it on their own machine, in a browser, against a real
cluster.

- `tutor/` is the runner: a local FastAPI server and the one page it serves.
  The page is plain HTML, CSS, and JavaScript with no build step.
- `lessons/` is the course. `lessons/course.yaml` lists the chapters. Each
  chapter is a directory of markdown steps, starter and solution files, and
  a `reference.md` for the AI tutor.
- `tutor/checks/` holds one function per step that decides whether the step
  is done, in one module per chapter.
- `tutor/health.py` decides whether the cluster itself works, and restarts
  what is broken on a cluster the tutorial created.
- `tests/` holds the unit tests and `tests/e2e/walk.py`, which does every
  chapter the way a learner would.

Read these before a change that goes beyond a small fix:

- [README.md](README.md): what the learner is told.
- [docs/design.md](docs/design.md): how the pieces fit, the lesson format,
  and how to add a step, a page, or a chapter.
- [plan.md](plan.md): the plan for more chapters and for following Substrate
  releases. It is locked. Do not start one of its phases, and do not change
  one of its decisions, unless you are asked to.

## Build and test commands

```sh
./start.sh                                  # creates .venv, installs packages, opens the page
.venv/bin/python -m pip install -r requirements-dev.txt   # once, for the tests
.venv/bin/python -m pytest -q               # the unit tests; they need no cluster
node --check tutor/static/app.js            # the page's script has no other check
```

CI runs the unit tests on Python 3.11 and 3.13, and `shellcheck start.sh`.
Write Python that 3.11 accepts.

## After every change

Do these before you say the work is done:

1. Run the unit tests, and `node --check` if you changed the page's script.
2. **Check that [README.md](README.md) is still true, and update it in the
   same change if it is not.** The README states, among other things:
   - the chapters that exist, with their step counts and lengths,
   - what the learner needs installed, and how to start,
   - the three ways to get a cluster, and what each creates,
   - what the tutor does, and what Settings offers,
   - where files live, and what cleaning up deletes,
   - what has been verified and what has not, on a local cluster and on
     GKE, under "Status",
   - the commands under "Working on the tutorial".
3. Retake `docs/images/page.png` or `docs/images/map.png` if the page no
   longer looks like them.
4. Update [docs/design.md](docs/design.md) if you changed how a piece works,
   and the progress list at the top of [plan.md](plan.md) if you finished
   something the plan names.
5. Update this file if a command or a rule in it changed.

## Both kinds of cluster

The tutorial creates two kinds of cluster: a local one, with kind, and one
on GKE. **Every change must work on both.**

- Do not rely on something only one of them has. A local cluster has Docker
  on the learner's machine, one node, a registry at `localhost:5001`, and
  `linux/arm64` or `linux/amd64` after the machine. GKE has several nodes
  that come and go, an Artifact Registry repository, and slower answers.
- Read the cluster through `kubectl` and `kubectl ate`, which work on both.
  Ask Docker about the cluster only when `settings.cluster` is `kind`.
- A change that touches the cluster, a check, a lesson's commands, or setup
  is verified on both before you say it is done. Unit tests for it use data
  from both where they differ.
- Creating a GKE cluster costs money and needs a clear request, as
  "Security considerations" says. If you may not create one, say plainly
  that the change was not verified on GKE, and record it under "Status" in
  the README.
- A cluster the learner brought is only read, never changed.

## Code guidelines

- Keep the framework small. Prefer a convention to a new feature, and plain
  code to a new dependency. The page uses no framework.
- Checks are plain code. They never call a model, and the tutor never
  decides whether a step is done.
- The page's content security policy allows no inline script. Do not use
  the browser's own `alert`, `confirm`, or `prompt`. The page has `ask()` for
  confirmations.
- The console the learner types into is an allowlist, not a shell. A lesson
  may only show commands it accepts. The tests check this.
- Every source file starts with the license header in `boilerplate/`. That
  includes the starter and solution files under `lessons/`. Lesson markdown,
  `course.yaml`, and `chapter.yaml` do not carry one.
- A step is named by its key, `<chapter>/<step>`, in the API, the page, and
  the progress file.

## Lessons

- The learner knows Python. Do not assume they know Kubernetes, containers,
  or Go. Use plain words and short sentences.
- Every lesson is written for the Substrate release pinned in
  `tutor/config.py` (`SUBSTRATE_VERSION`), as if no other release existed.
- Before a lesson teaches a behaviour, confirm it on a cluster. Substrate's
  documents are sometimes wrong.
- A step needs its markdown, its start and solution files, a check, and a
  method in `tests/e2e/walk.py`. A chapter also needs a closing page and a
  `reference.md`.
- When you change what a step teaches, change its hints, its check, and the
  chapter's `reference.md` with it.

## Testing instructions

- Add or update a test with every change in behaviour.
- For a change to the page, look at it in a real browser. Unit tests do not
  run the page's script.
- To run a second copy of the tutorial without touching the learner's state,
  give it its own state, workspace, and port:

  ```sh
  TUTORIAL_STATE_DIR=/tmp/t TUTORIAL_WORKSPACE_DIR=/tmp/t/ws \
    .venv/bin/python -m tutor --port 8766 --no-browser
  ```

- The tutorial that the person has running serves the page's files from this
  directory. A change to them reaches their open page at once.
- `tests/e2e/walk.py` needs a real cluster. `--chapter ID` walks one
  chapter, and `--start CHAPTER/STEP` begins at one step. Both take what
  comes before as done. With `--reset` the walk first deletes every actor
  and template in the course's atespace, the course's tag, its namespaces,
  the files in `workspace/`, and the progress file. Run it only when you are
  asked to.
- A check that runs the learner's program gives it a stand-in for what it
  talks to: a stand-in model for `agent.py`, a stand-in `kubectl` for
  `frontdoor.py`. Such a check must never reach a real actor.
- The lessons use fixed ports on this machine: 8000 to 8009 for actor
  proxies, 8090 for the front door, 8100 and up for its actors. A walk from
  a second copy of the tutorial uses the same ports. While the person's own
  tutorial has proxies open, such a walk would send its messages to their
  actors. Look at what listens on those ports first, and do not walk then.
- To try something on the person's cluster, use objects of your own with
  names the course does not use, and delete them when you are done. Do not
  restart, stop, or break one of Substrate's own pods there. Break things
  on a test cluster.

## Code review

When you are asked to review a change, read the diff and the files around
it, not only the description. Report what you found, most serious first,
each with the file, the line, and an input or a state that shows the
problem. Say what you checked and what you did not. Look for:

- **Wrong behaviour**, first of all in what can change or delete something:
  `tutor/health.py`, `tutor/runner.py`, `tutor/setup/`, and the checks that
  run the learner's program.
- **A broken rule from this file.** The ones most often at risk: both kinds
  of cluster, the allowlist of console commands, the three guards on every
  route, credentials removed from what the tutor and the console show, and
  no project ID, key, or personal path in any file.
- **A lesson, a check, and a tutor reference that disagree.** What a lesson
  tells the learner to do must pass its check, and the chapter's
  `reference.md` must say the same. The tutor repeats what the reference
  says, also when it is wrong or can be read two ways.
- **A check that passes before the learner did the step**, or that fails for
  a reason that is not the learner's work.
- **A claim in README.md, docs/design.md, or plan.md that the code does not
  keep**, above all under "Status".
- **Tests that would still pass with the change taken out.**

A review changes nothing unless you are asked to fix what you find.

## Security considerations

- Never commit `.env`, `.tutorial/`, or `workspace/`. git ignores them.
- Never put a Google Cloud project ID, an API key, a token, or a personal
  path into a file, a test, a commit message, or a CI setting file. Use a
  made-up value such as `my-project-123`.
- Do not delete or change the learner's cluster, their `.tutorial/` state,
  or their `workspace/` files unless you are asked to. Deleting a cluster,
  and creating one on GKE, which costs money, always need a clear request.
- The runner listens on this machine only, checks the `Host` and `Origin` of
  every request, and requires a session header. Keep all three when you add
  a route.
- Remove credentials from anything sent to the tutor model or shown in the
  console, as `tutor/environment.py` does.

## Commits and pull requests

- Commit and push only when you are asked to.
- Never add a `Signed-off-by` line. Only a person can certify the Developer
  Certificate of Origin that [CONTRIBUTING.md](CONTRIBUTING.md) describes.
- Do not add an AI co-author or "assisted-by" trailer.
- Keep a commit message short and plain: what changed, and why when the
  change does not make it obvious.
- Someone else, or another agent, may be working in this checkout. For a
  large change, work on a branch in a separate checkout, and rebase before
  you merge.
