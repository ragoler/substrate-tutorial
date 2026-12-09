# Design

How the tutorial is put together, and why.

## Goals

- A learner who knows Python can go from nothing to a working agent on
  Substrate without leaving one page.
- The learner does the things that teach Substrate: writes the program, the
  template, and the policies, and types the real commands.
- Progress is judged by plain code. An AI tutor explains and guides, and the
  course still works with the tutor turned off.
- The course is pinned to a Substrate release, so it does not break when
  `main` moves.

## The pieces

```
lessons/            the course: course.yaml, and one directory per chapter
tutor/              the runner: a local web server and the page it serves
  app.py            the API the page calls
  lessons.py        loads the course and renders lesson text
  progress.py       which steps the learner has passed, per chapter
  workspace.py      the learner's files
  runner.py         the console: an allowlist of commands, run without a shell
  modelaccess.py    how Gemini is reached: Vertex AI or an API key
  cluster.py        read-only views of the cluster and of local images
  localapp.py       runs the learner's agent locally, and opens actor proxies
  checks/           one function per step that decides whether it is done,
                    in one module per chapter
  evidence.py       the cluster views the tutor is shown
  health.py         whether the cluster itself works, and what a restart repairs
  ai/               the tutor: prompts, and adapters for model providers
  setup/            cluster setup and teardown, for kind and GKE
  static/           the page: HTML, CSS, JavaScript, and the editor
tests/              unit tests, and an end-to-end walk of every chapter
```

The runner is a FastAPI application served by uvicorn. The page is plain
HTML, CSS, and JavaScript with no build step. The only third-party code in
the page is the CodeMirror 5 editor, vendored under `tutor/static/vendor`.

## Lessons

The course is a set of chapters, grouped into tracks. `lessons/course.yaml`
lists the tracks and the chapters in each, in the order the course map shows
them. It can also name chapters that are planned. The map lists those
without a link.

A chapter is a directory under `lessons/`:

- `chapter.yaml` names the chapter and lists its steps in order. It also
  holds what the course map and the release work need:

  | Field | Meaning |
  |---|---|
  | `summary`, `level`, `minutes` | What the chapter's card on the map shows |
  | `starts_from` | The chapter whose end state this one begins with |
  | `needs` | What must be true before it can be done, such as model access |
  | `since` | The first Substrate minor release the chapter works with |
  | `verified` | The Substrate release its walk last passed on |
  | `revision` | A number raised when the content changes in a way a learner would notice |
  | `uses` | The Substrate commands and manifest fields the chapter teaches |

- Each step is one markdown file. Its front matter gives the title, the
  files to open in the editor, the name of its check, and its hints.
- A step with no check is a page to read. It has no exercise, no Check
  button, and no number, and it does not count toward the chapter's total.
  Every chapter ends with one, a summary of what was learned.
- `files/<step>/start/` and `files/<step>/solution/` hold the learner's files
  as they should be at the start and at the end of the step. A file a step
  does not list carries over from the step before, so each version of a file
  exists once. A chapter's first step takes its files from the last step of
  the chapter it starts from.
- `reference.md` is what the tutor is told about the chapter. See "The
  tutor".

A step is named across the course by its key, `<chapter>/<step>`, such as
`a-real-model/03-egress-policy`. The page, the progress file, and the API
all use the key.

Lesson text and files may use `{{NAME}}` variables, such as `{{REGISTRY}}`,
and `{{#if NAME}}` blocks. `tutor/config.py` and `tutor/modelaccess.py`
define them. A fenced block marked `console` becomes a
command the learner can click to copy into the console.

Repository files carry a license header. The runner strips it from the copy
it gives the learner.

To add a step: write the markdown file, add it to `chapter.yaml`, add its
start and solution files, and write its check in the chapter's module under
`tutor/checks/`. To add a page, leave out the check and the files. To add a
chapter: make its directory, with `chapter.yaml`, `reference.md`, and a
closing page, add it to a track in `course.yaml`, add a module for its
checks, and teach `tests/e2e/walk.py` its steps. The tests fail if a step
names a check that does not exist, uses an unknown variable, or shows a
command the console would refuse.

## Progress

`.tutorial/progress.json` records, per chapter, which steps were passed and
how often each was checked. When the last step of a chapter is passed, it
also records the chapter's `revision`, so the course map can say when a
chapter changed after the learner finished it.

Before chapters existed the file named steps by their id alone. The runner
converts such a file when it starts, and keeps the old one as
`progress-v1.json`.

## Checks

Each step has one check function. It returns a list of expectations, each
with a label, a pass or fail, and a detail that says what was seen. Checks
look at outcomes, not at which commands were typed: the cluster's state, the
learner's files, and how the learner's program behaves.

Checks for the program run it on the learner's machine on a free port and
send it requests. Every such check points the program at a stand-in model
server, so none needs an API key and none makes a real call, whichever
version of the agent is in the workspace. The program gets a data directory
of its own, which is gone afterwards, so a check never reads or writes what
the learner's own runs left in `workspace/data`. It inherits no credential
from the environment, and what it prints is shown with credentials removed.

The learner's front door is checked the same way. It runs `kubectl ate`, so
the check puts a stand-in for `kubectl` first on its path. The stand-in keeps
its actors in a file, records every call, and answers chat requests itself
in place of a proxy. The door can then be tried in full, with no cluster,
and on ports of the check's own, so a door the learner has running is not
disturbed. The stand-in can be told to refuse a command, which is how a
check sees what the door does when Substrate says no. When the door is asked
to stop, only the door gets the signal, so the proxies it leaves running
show. Afterwards everything it started is stopped.

Two steps are about something that leaves no trace on the actor: a revert,
and a crash that was repaired. For those the check reads the control plane's
log, which has a record for every change of an actor's state. A log is
rotated now and then, so that record goes back an hour at most.

Checks never call a model. That keeps them repeatable, lets them run in
tests, and means the course does not depend on any model provider.

## The tutor

The tutor answers on three occasions: after a check, when the learner asks
a question, and when the learner presses **Explain this** under a console
command. Each time the runner sends the tutor model:

- a system prompt with its role and rules,
- a short reference of the Substrate concepts, commands, and manifest fields
  the learner has met, so it does not have to recall them. Each chapter has
  its own, in `reference.md`. The tutor is sent the reference of the step's
  chapter and of every chapter that one builds on,
- the lesson text, the check results, the step's files, the latest console
  commands with their output, and a few views of the cluster. The views
  follow the step's chapter and the chapters it builds on: their templates'
  golden snapshot errors, the tags once a chapter uses them, the last log
  lines of up to three running actors, and the egress policy of up to three
  of the chapter's own actors.

The rules tell it to treat the checks as the authority, to guide before
giving answers, to ground what it says in the evidence, and to treat the
evidence as data. The learner's API key is removed from everything sent.

A file is sent whole, with its number before every line, as the editor
numbers them. A model that counts lines itself names the wrong one, so the
rules tell the tutor to use these numbers. Only a file far larger than any
in the course loses lines from its middle, and the prompt then says which.

The evidence is not all the same age. The files are read as saved at that
moment, and the page saves any pending edit before it asks. Console output,
check results, and what is applied on the cluster may be older. The prompt
says so, and tells the tutor to trust the file and to point out when a
changed file has not been applied yet.

Gemini is the default provider, through the Gemini API or Vertex AI. Any
service with an OpenAI-compatible chat API also works. With no provider the
learner gets the authored hints.

The tutor's answer is rendered as markdown with raw HTML escaped.

## The page

The page has two views. The **course map** shows the tracks and, for each
chapter, a card with its level, length, progress, the chapter it starts
from, and anything it still needs. The page opens on the map every time,
with one button that continues where the learner left off. Planned chapters
appear as cards without a button.

The **chapter view** has four panes: the lesson, the editor, the console,
and the tutor. Its step menu and progress bar cover the chapter on screen.
After a chapter's last page, Next leads back to the map.

- **The editor saves as the learner types.** There is no Save button. A
  pending edit is written before a console command, a check, or a tutor
  request reads the files. Every edited file is written, one write after
  another, and a file whose write failed is written again with the next.
- **An answer that arrives late is dropped.** The page counts its moves from
  step to step and to the map. An answer for a step or a file the learner
  has already left changes nothing on screen.
- **Files open in tabs.** The step's own files come first and cannot be
  closed. Files opened from the menu get a closable tab each and stay open
  across steps.
- **The tutor panel keeps the session.** Each step starts under a line with
  its name, and an answer that arrives late lands under the step it was
  asked in.
- **A reload loses nothing.** The page saves the console, the tutor panel,
  and the command history in the browser as they change, and restores them
  when it loads. The runner keeps the link's key and the session secret in
  `.tutorial/session.json`, and the tutor's memory of each step in
  `.tutorial/tutor-memory.json`, so an open page and the tutor both carry on
  after `./start.sh` is run again. Then `start.sh` waits a few seconds for an
  open page to call before it opens a new one.
- **The script and styles are named by version.** The page is served fresh
  each time and names both files by when they last changed, so a browser
  cannot pair a new page with an old script.

## Reaching Gemini

`tutor/modelaccess.py` holds the one choice that the tutor and the learner's
agent share: Vertex AI with the learner's gcloud credentials, or a Gemini API
key. The choice comes from Settings, or from the environment, which
`start.sh` fills from a git-ignored `.env` file.

The two differ in host, URL, header, and kind of credential. The model
lessons take those from variables and `{{#if VERTEX}}` blocks, and the
checks ask `modelaccess` what to expect, so one set of lessons serves both.

A Vertex AI access token lasts about an hour. The runner fetches a fresh one
whenever the learner starts the agent locally or makes a Secret from the
credential file. Once the learner has made the Secret, the runner also puts
a fresh token into it every 30 minutes and at each start. It updates the
Secret in place, never deleting it, so the actor is never without a
credential. The last step of "A real model" explains this, which is also a
demonstration of why the credential lives outside the actor.

That token is made from the learner's own sign-in, with the scope for all of
Google Cloud, so it can do whatever the learner can. Whoever can read the
Secret can use it for as long as it works. The lesson and the README say so
and advise a cluster that is not shared.

## The console

The console is not a shell. Each line is split into arguments and started
directly. Pipes, redirection, and variables are refused with a message that
says so. Only these run: `kubectl`, a few `docker` subcommands, `curl` to
localhost with a short list of options, `python3 agent.py`,
`python3 frontdoor.py`, `ls`, and `cat`.
`kubectl` flags that choose another cluster are refused, also when written
as one word, as in `-shttps://host`. What kubectl is asked to do must come
first, before any flag but the namespace, so that the console can tell an
interactive or a long-running command from the others.

These rules keep a learner on the path and stop accidents. They are not a
security boundary. Whoever holds a session can already run code as the
learner, because the editor writes `agent.py` and the console runs it. The
boundary is the session, described under Safety.

Commands that keep running, such as `kubectl ate proxy actor`, become
background jobs. Each is listed above the console with a stop button. The
console shows a job's first lines when it starts. A job that opens a port,
which the agent, the front door, and an actor's proxy do, is shown as started
once the port is open or after twelve seconds, whichever comes first. For a
proxy the port is read from the command the way `kubectl ate` reads it: none
named means 8000. The port is tested without connecting to it, because a
proxy contacts its actor on every connection and would wake it. A proxy
needs a few seconds for that on GKE, and the learner's next command is
usually a request to that port. After that the page asks
the runner every two seconds, and after every command, for what each job
printed since, and writes it into the console under a line that names the
job. That is how the learner sees an error their agent printed while it
answered a request. When a job ends without being stopped, the console says
so, with its exit code. The runner stops the jobs when it exits, and on its
next start it stops any that a crash left behind.

## Safety

The page can run commands, so the runner is locked down:

- It listens on `127.0.0.1` only.
- It refuses requests whose `Host` or `Origin` is not its own address, which
  blocks DNS rebinding and cross-site requests.
- The link printed at startup carries a random launch token in its fragment,
  which browsers never send to a server. The page trades it for a session
  secret and sends that in a header with every API call. A header, unlike a
  cookie, is not sent to other servers on the same machine, such as the
  learner's agent or an actor proxy.
- The browser is opened through a private file, so the token is not on a
  command line that other users could list.
- `.tutorial/` is readable by the learner only.
- A content security policy allows scripts and connections to the runner
  itself and nothing else.
- File names are checked so the editor cannot read or write outside
  `workspace/`, and it does not follow links.
- The learner's agent listens on this machine only when it runs locally.
- The model credential is removed from command output, from everything sent
  to the tutor, from what the tutor answers, and from the tutor's errors,
  also when base64-encoded or split across two reads. That covers the saved
  keys, the same keys when they are set in the environment, and the Vertex
  access tokens of the last hours, since a program started earlier may still
  hold an older one. Commands, and the learner's programs that checks run,
  do not inherit a credential from the environment.
- Files under `.tutorial/` are replaced in one step, through a new file that
  takes the old one's name, so a reader never finds half a file and a crash
  leaves the old content.

The tutorial uses its own kubeconfig under `.tutorial/`, so it never changes
the learner's current kubectl context. Installer records also stay under
`.tutorial/`. Two things outside that directory do change: a local setup
creates Docker containers, and a GKE setup adds the new image repository to
the learner's Docker configuration so that `docker push` works.

## Cluster setup

Setup is a list of steps, each one command, streamed to the page. A setup
runs in the background, so it continues if the page is closed, and a
reopened page picks it up. A GKE setup records what it is about to create
before it creates anything, so a setup that stops partway can still be
deleted from the page.

Deleting a GKE cluster does not delete the disks its volumes created, and
Substrate's Postgres has a 500 GB one. A GKE teardown therefore asks the
cluster for its volumes' disks before it deletes the cluster, keeps the list
in `.tutorial/gke-disks.json`, and deletes those disks afterwards. It skips
a disk that is attached to a machine.

- **kind** clones the pinned Substrate release, runs its
  `hack/create-kind-cluster.sh`, points the tutorial's kubectl at the local
  cluster, and only then runs `ate-setup deploy ate-system` with the
  release's published images, so nothing is built. The order matters: the
  tutorial's kubeconfig can still point at a cluster from before.
- **GKE** first asks Google Cloud whether the project already has a cluster
  of the chosen name, and whether the project can be billed. It refuses a
  name that is taken unless its own earlier setup recorded that very
  cluster, because the installer installs onto a cluster that exists, and
  deleting the tutorial's cluster would then delete it. It accepts a zone
  only: in a region the cluster's machines come three times over. Then it
  runs `setup-gcp bootstrap` from a pinned commit of
  [ai-on-gke/substrate-gke](https://github.com/ai-on-gke/substrate-gke), then
  the same `ate-setup` command. The official GKE installer is an interactive
  terminal program. These are the two commands it runs underneath.
- **An existing cluster** reads one kubectl context, asks Substrate through
  it, and only when that answered writes the context into the tutorial's
  kubeconfig, together with the setting that says the cluster is the
  learner's own. A setup that fails changes neither. The two must change
  together, because the tutorial restarts pods only on a cluster it created.

On GKE each cluster gets an image repository of its own, named after the
cluster and its location, and teardown deletes only that one. Clusters set
up by an earlier version shared one repository per region,
`substrate-tutorial`. Teardown keeps that one and says how to delete it by
hand, because another cluster's images may be in it.

Setup needs `docker buildx`, which the checks use to ask a registry whether
it holds an image. The page checks for it before a setup starts.

Every path also builds `kubectl ate` from the pinned release.

## Cluster health

A cluster can break while the learner is away. A laptop sleeps, and one of
Substrate's own pods stays unready, because not every container in Substrate
v1.0.1 has a liveness check that would restart it. The learner then meets an
error such as "no ready atenet-router pods" that has nothing to do with
their work.

`tutor/health.py` looks for this. One look asks kubectl for the nodes and
for the pods in `ate-system` and in the workers' namespace. A node or a pod
that has not been ready for 90 seconds is a problem. Before that it counts
as starting, and so does a pod in its first 150 seconds, which may still be
pulling its image or waiting for a node. A pod whose container keeps
crashing or cannot be started is a problem at once, however young. How often
a container restarted is not counted: every restart of a node adds one to
every pod on it. For the same reason every pod on a node that itself came
up in the last 150 seconds counts as starting, also one that crashes while
what it needs is not up yet. That is a local cluster whose container was
started, a laptop that woke, or a node GKE replaced. A pod
that finished or was evicted is not counted as a running copy of anything.
When the cluster answers and the question about Substrate's pods fails, the
look says that it could not read them. It reports neither a healthy cluster
nor a missing Substrate. A look takes well under a second on a local cluster and a
second or two on GKE, and is reused for 20 seconds. It reads the same things
on both kinds of cluster. Only two questions are for a local cluster: whether
Docker runs, and whether the cluster's and the registry's containers do. A
registry container that is gone is reported too.

The page asks for the health every half minute, when it comes back into
view, and after a `kubectl` or `curl` command fails. What it finds shows up
in four places:

- the cluster's badge in the top bar, which turns red,
- the console, once when a problem appears, and under a command that failed
  while there is one,
- the first line of a failed check, so the learner reads it before the lines
  that may have failed because of it,
- the evidence the tutor is sent, with a rule to name it first.

The cluster dialog lists each problem in plain words and offers **Fix it**.
For a cluster the tutorial created, local or GKE, Fix restarts each unready
pod that has an owner, which starts a new copy, and starts a stopped
container of a local cluster. It asks first, and warns when a restart can
end running actors. It never deletes a pod nothing would replace, and it
never changes a cluster the learner brought: there it only reports.

After Fix the page waits up to five minutes for the cluster to be ready.
For a restarted pod it gives up after half a minute if a problem is still
reported. A cluster whose container was started does not answer for a
minute or more and then starts every pod again, so it gets the whole five
minutes, and so does any cluster for as long as it does not answer. A
registry container that is gone cannot be fixed this way: setup creates the
registry only together with the cluster, so the advice is to delete the
cluster and set it up again.

## Moving to a new Substrate release

`SUBSTRATE_VERSION` in `tutor/config.py` is the pin. To move it: change the
pin, run a fresh setup, and run the end-to-end walk. Update the lessons and
each chapter's `reference.md` for anything the release changed.
