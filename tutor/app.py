# Copyright 2026 The Agent Substrate Authors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""The web application: the page, and the API the page calls."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, checks, cluster, config, evidence, health, lessons, modelaccess, progress, workspace
from .ai import Message, TutorError, prompts
from .config import Settings
from .environment import redact
from .runner import JobManager, parse, port_in_use
from .setup import SetupRun, gke, kind
from .setup import Step as SetupStep

SESSION_HEADER = "X-Tutor-Session"
# The first line of a failed check when the cluster itself is broken, and what the learner is told to do.
CLUSTER_WORKS = "The cluster is working"
CLUSTER_TROUBLE = (
    "This is a problem with the cluster, not with your work. What failed may have failed only because of it. "
    "Click the cluster's name at the top of the page to fix it, then try again."
)
# The page says which version of itself it is, so a page that was left open
# across an update of the tutorial is told to reload.
PAGE_HEADER = "X-Tutor-Page"
OUTDATED_PAGE = "This page is from an older version of the tutorial. Reload it to continue."
_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


def _same(supplied: str, expected: str) -> bool:
    """Compares two secrets in constant time, whatever characters were supplied."""
    return secrets.compare_digest(supplied.encode(), expected.encode())


class SessionRequest(BaseModel):
    token: str


class RunRequest(BaseModel):
    command: str


class FileBody(BaseModel):
    content: str


class StepRequest(BaseModel):
    step: str


class AskRequest(BaseModel):
    step: str
    question: str


class ExplainRequest(BaseModel):
    step: str
    job: str = ""
    # When that command started. The runner numbers its commands from 1 again after a restart,
    # so the number alone can name another command than the one the link was made for.
    started: float = 0
    # The command. For one the console refused to run, which has no job, also the refusal.
    command: str = ""
    message: str = ""


class SettingsRequest(BaseModel):
    model_access: str | None = None
    vertex_project: str | None = None
    vertex_location: str | None = None
    gemini_api_key: str | None = None
    forget_gemini_key: bool = False
    tutor_provider: str | None = None
    tutor_model: str | None = None
    tutor_base_url: str | None = None
    tutor_api_key: str | None = None
    agent_port: int | None = None


class SetupRequest(BaseModel):
    mode: str
    project: str = ""
    location: str = ""
    cluster: str = ""
    context: str = ""
    registry: str = ""
    platform: str = ""


def _ndjson(events: AsyncIterator[dict]) -> StreamingResponse:
    async def lines() -> AsyncIterator[bytes]:
        async for event in events:
            yield (json.dumps(event) + "\n").encode()

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


def _load_memory() -> dict:
    """What the tutor is told about earlier in the course, kept across restarts."""
    try:
        saved = json.loads((config.STATE_DIR / "tutor-memory.json").read_text())
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _results(saved: object) -> list[dict]:
    """One step's saved check results, without the entries that have the wrong shape."""
    results = []
    for result in saved if isinstance(saved, list) else []:
        if isinstance(result, dict) and isinstance(result.get("label"), str) and isinstance(result.get("ok"), bool):
            detail = result.get("detail")
            results.append({"label": result["label"], "ok": result["ok"], "detail": detail if isinstance(detail, str) else ""})
    return results


def _turns(saved: object) -> list[Message]:
    """One step's saved exchange with the tutor, without the entries that have the wrong shape."""
    turns = []
    for turn in saved if isinstance(saved, list) else []:
        if isinstance(turn, dict) and isinstance(turn.get("role"), str) and isinstance(turn.get("text"), str):
            turns.append(Message(turn["role"], turn["text"]))
    return turns


def create_app(
    launch_token: str | None = None,
    allowed_hosts: set[str] | None = None,
    session: str | None = None,
    instance: str | None = None,
) -> FastAPI:
    """Builds the application.

    launch_token is the secret in the link the runner prints. The page trades
    it for a session secret, which it then sends in a header with every call.
    A header, unlike a cookie, is not sent to other servers on this machine,
    such as the learner's agent or an actor proxy. allowed_hosts lists the
    Host header values to accept.
    """
    launch_token = launch_token or secrets.token_urlsafe(24)
    session = session or secrets.token_urlsafe(32)
    instance = instance or secrets.token_hex(8)
    course = lessons.load_course()
    # A progress file from before chapters existed is converted once.
    progress.migrate(course.key_of_old_id)

    def note_finished(chapter: lessons.Chapter, saved: dict) -> None:
        """Records the revision of a chapter the first time all its steps are passed."""
        done = all(progress.entry(saved, s.key).get("passed") for s in chapter.exercises)
        if done and "finished_revision" not in progress.chapter(saved, chapter.id):
            progress.mark_finished(chapter.id, chapter.revision)

    # Progress recorded before revisions were kept: a finished chapter was finished as it is now.
    for _chapter in course.chapters:
        note_finished(_chapter, progress.load())
    jobs = JobManager()
    check_lock = asyncio.Lock()
    memory = _load_memory()

    def keyed(saved: object) -> dict:
        """What was saved per step, under today's step keys. Steps that no longer exist are dropped."""
        found = {}
        for step, value in (saved if isinstance(saved, dict) else {}).items():
            key = step if "/" in step else course.key_of_old_id(step)
            if key:
                found[key] = value
        return found

    # Both are kept per step, under the step's key.
    last_results: dict[str, list[dict]] = {step: _results(results) for step, results in keyed(memory.get("results")).items()}
    conversations: dict[str, list[Message]] = {step: _turns(turns) for step, turns in keyed(memory.get("conversations")).items()}

    def remember() -> None:
        """Saves the check results and the tutor's exchanges, so a restart does not make the tutor forget."""
        saved = {
            "results": last_results,
            "conversations": {step: [{"role": m.role, "text": m.text} for m in turns[-8:]] for step, turns in conversations.items()},
        }
        config._write_private(config.STATE_DIR / "tutor-memory.json", json.dumps(saved))
    setup: dict[str, SetupRun | None] = {"run": None}

    async def keep_secret_fresh() -> None:
        """Renews the access token in the learner's Secret, now and then while the tutorial runs."""
        while True:
            try:
                await asyncio.to_thread(modelaccess.renew_secret, Settings.load())
            except Exception:  # a renewal that fails must not stop the next one
                pass
            await asyncio.sleep(modelaccess.SECRET_RENEWAL_SECONDS)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        renewal = asyncio.create_task(keep_secret_fresh())
        yield
        renewal.cancel()
        if setup["run"]:
            await setup["run"].cancel()
        await jobs.stop_all()

    app = FastAPI(title="Agent Substrate Tutorial", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.exception_handler(workspace.WorkspaceError)
    async def refused_file(request: Request, err: workspace.WorkspaceError):
        # A folder or a link where a step's file should be. Opening a step must say so, not fail.
        return JSONResponse({"detail": str(err)}, status_code=400)

    app.state.launch_token = launch_token
    app.state.session = session
    # Set once a page that holds the session has called, so a restart need not open a second tab.
    app.state.page_seen = False
    app.state.jobs = jobs

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Only this machine may talk to the runner, and only pages it served.
        host = request.headers.get("host", "")
        if allowed_hosts is not None and host not in allowed_hosts:
            return JSONResponse({"detail": "unexpected Host header"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and allowed_hosts is not None and origin not in {f"http://{name}" for name in allowed_hosts}:
            return JSONResponse({"detail": "unexpected Origin header"}, status_code=403)
        path = request.url.path
        if path.startswith("/api/") and path != "/api/session":
            if not _same(request.headers.get(SESSION_HEADER, ""), session):
                return JSONResponse({"detail": "not signed in"}, status_code=401)
            page = request.headers.get(PAGE_HEADER)
            if page == page_version():
                app.state.page_seen = True
            elif page is not None or request.headers.get("sec-fetch-mode"):
                # A browser page whose script does not match this server: it would call
                # routes that changed. Other callers, such as the tests, send neither header.
                return JSONResponse({"detail": OUTDATED_PAGE, "reload": True}, status_code=409)
        response = await call_next(request)
        # The page loads nothing from other sites and runs no inline script.
        response.headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if path.startswith("/static/"):
            # Ask before reusing a copy, so the page and its script never come from different versions.
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/")
    async def index():
        # The page holds no secrets. It can do nothing until it has a session.
        return HTMLResponse(_versioned_page(), headers={"Cache-Control": "no-store"})

    @app.post("/api/session")
    async def open_session(body: SessionRequest):
        if not _same(body.token, launch_token):
            raise HTTPException(401, "That link is not valid for this copy of the tutorial.")
        return {"session": session}

    app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")

    # State ---------------------------------------------------------------------

    def variables(settings: Settings) -> dict[str, str]:
        registry = settings.registry or config.KIND_REGISTRY
        images = {tag: cluster.pushed_image(tag, registry) or "" for tag in config.IMAGE_TAGS} if settings.cluster else {}
        return config.lesson_variables(settings, images)

    async def refresh_credential_file(settings: Settings) -> str:
        """Brings the file a Secret is made from up to date. Returns an error message, or nothing."""
        try:
            await asyncio.to_thread(modelaccess.write_credential_file, modelaccess.resolve(settings))
        except modelaccess.ModelAccessError as err:
            return str(err)
        return ""

    def step_or_404(key: str) -> tuple[lessons.Chapter, lessons.Step]:
        """Finds a step by its key, "chapter/step"."""
        try:
            return course.step(key)
        except KeyError:
            raise HTTPException(404, "no such step") from None

    def current_step(saved: dict) -> str:
        """The key of the step the learner left. Empty when there is none, or when that step no longer exists."""
        key = saved.get("current", "")
        try:
            course.step(key)
        except KeyError:
            return ""
        return key

    def chapter_card(chapter: lessons.Chapter, saved: dict, missing_model: str) -> dict:
        """What the course map shows for one chapter."""
        steps = [
            {
                "id": s.key,
                "title": s.title,
                "part": s.part,
                "summary": s.summary,
                "passed": progress.entry(saved, s.key).get("passed", False),
                "page": s.is_page,
            }
            for s in chapter.steps
        ]
        exercises = [s for s in steps if not s["page"]]
        passed = sum(1 for s in exercises if s["passed"])
        attempted = any(progress.entry(saved, s.key).get("attempts") for s in chapter.steps)
        done = passed == len(exercises)
        # Where "Continue" goes: the step the learner left, or the first one still to pass.
        current = current_step(saved)
        resume = current if current.partition("/")[0] == chapter.id else next(
            (s["id"] for s in exercises if not s["passed"]), steps[0]["id"]
        )
        before = chapter.before
        finished = progress.chapter(saved, chapter.id).get("finished_revision")
        return {
            "id": chapter.id,
            "title": chapter.title,
            "summary": chapter.summary,
            "level": chapter.level,
            "minutes": chapter.minutes,
            "steps": steps,
            "total": len(exercises),
            "passed": passed,
            "started": attempted or current.partition("/")[0] == chapter.id,
            "done": done,
            "resume": resume,
            "starts_from": {
                "id": before.id,
                "title": before.title,
                "done": all(progress.entry(saved, s.key).get("passed") for s in before.exercises),
            } if before else None,
            # Why the chapter cannot be done right now, if it cannot.
            "needs": missing_model if chapter.needs_model else "",
            # The chapter changed after the learner finished it.
            "updated": done and finished is not None and finished < chapter.revision,
        }

    @app.get("/api/state")
    async def state():
        settings = Settings.load()
        saved = progress.load()
        access = modelaccess.resolve(settings)
        # A local setup that stopped partway saved no settings. Its cluster is found by its container.
        unfinished_local = not settings.cluster and not settings.gke_cluster and await asyncio.to_thread(local_cluster_left_behind)
        return {
            "cluster": {
                "mode": settings.cluster,
                "local_left_behind": bool(unfinished_local),
                "registry": settings.registry,
                "platform": settings.platform,
                "gke_project": settings.gke_project,
                "gke_location": settings.gke_location,
                "gke_cluster": settings.gke_cluster,
            },
            "setup": {
                "running": bool(setup["run"] and setup["run"].running),
                "kind": setup["run"].kind if setup["run"] else "",
            },
            "substrate_version": config.SUBSTRATE_VERSION,
            # Names this copy of the tutorial, so the page restores only its own console and tutor panel.
            "instance": instance,
            "course": {
                "title": course.title,
                "tracks": [
                    {
                        "id": track.id,
                        "title": track.title,
                        "summary": track.summary,
                        "chapters": [chapter_card(c, saved, modelaccess.missing(access)) for c in track.chapters],
                        "planned": [{"title": item.title, "summary": item.summary} for item in track.planned],
                    }
                    for track in course.tracks
                ],
            },
            # The step the learner left, as "chapter/step". Empty before they open one.
            "current": current_step(saved),
            "tutor": ai.status(settings),
            # How Gemini is reached, by the tutor and by the learner's agent.
            "model": {
                "access": access.mode,
                "project": access.project,
                "location": access.location,
                "has_gemini_key": bool(config.gemini_api_key()),
                "missing": modelaccess.missing(access),
            },
            "settings": {
                "tutor_provider": settings.tutor_provider,
                "tutor_model": settings.tutor_model,
                "tutor_base_url": settings.tutor_base_url,
                "has_tutor_key": bool(config.tutor_api_key()),
                "agent_port": config.local_agent_port(settings),
            },
            "defaults": {
                "gke_project": os.environ.get("GOOGLE_CLOUD_PROJECT", ""),
                "gke_zone": config.DEFAULT_GKE_ZONE,
                "gke_cluster": gke.DEFAULT_CLUSTER,
            },
        }

    @app.post("/api/settings")
    async def save_settings(body: SettingsRequest):
        settings = Settings.load()
        if body.tutor_provider is not None:
            if body.tutor_provider not in ("gemini", "openai-compatible", "none"):
                raise HTTPException(400, "unknown tutor provider")
            settings.tutor_provider = body.tutor_provider
        if body.model_access is not None:
            if body.model_access not in (modelaccess.VERTEX, modelaccess.API_KEY):
                raise HTTPException(400, "unknown model access")
            settings.model_access = body.model_access
        for name in ("tutor_model", "tutor_base_url", "vertex_project", "vertex_location"):
            value = getattr(body, name)
            if value is not None:
                setattr(settings, name, value.strip())
        if body.agent_port is not None and body.agent_port != config.local_agent_port(settings):
            if not 1024 <= body.agent_port <= 65535:
                raise HTTPException(400, "The agent's port must be between 1024 and 65535.")
            if body.agent_port in config.PROXY_PORTS:
                raise HTTPException(400, "Ports 8000 to 8009 are taken by the actor proxies in the lessons. Choose another port.")
            settings.agent_port = body.agent_port
        if not settings.tutor_model:
            settings.tutor_model = config.DEFAULT_GEMINI_MODEL
        # Everything above only looked at the request. A request that was refused has changed nothing.
        if body.forget_gemini_key:
            config.GEMINI_KEY_FILE.unlink(missing_ok=True)
        if body.gemini_api_key is not None and body.gemini_api_key.strip():
            config.save_gemini_api_key(body.gemini_api_key)
        if body.tutor_api_key is not None and body.tutor_api_key.strip():
            config.save_tutor_api_key(body.tutor_api_key)
        settings.save()
        return await state()

    # Steps and files -----------------------------------------------------------

    @app.get("/api/steps/{chapter_id}/{step_id}")
    async def get_step(chapter_id: str, step_id: str):
        chapter, step = step_or_404(f"{chapter_id}/{step_id}")
        settings = Settings.load()
        values = await asyncio.to_thread(variables, settings)
        for name in step.files:
            content = lessons.learner_file(chapter, step.index, name, "start", values)
            if content is not None:
                workspace.ensure(name, content)
        progress.set_current(step.key)
        if "CREDENTIAL_FILE" in lessons.variable_names(step.body):
            await refresh_credential_file(settings)
        entry = progress.entry(progress.load(), step.key)
        return {
            # The step's key, "chapter/step". The page uses it wherever it names a step.
            "id": step.key,
            "chapter": {"id": chapter.id, "title": chapter.title},
            # A page, such as the closing summary, has no number and is not counted.
            "number": None if step.is_page else chapter.exercises.index(step) + 1,
            "total": len(chapter.exercises),
            "page": step.is_page,
            "title": step.title,
            "part": step.part,
            "html": lessons.render(step, values),
            "files": step.files,
            "hints": len(step.hints),
            "needs_cluster": step.needs_cluster,
            "passed": entry.get("passed", False),
            "attempts": entry.get("attempts", 0),
            "results": last_results.get(step.key),
            # Both stay inside the chapter. After the last step the learner goes back to the course map.
            "previous": chapter.steps[step.index - 1].key if step.index else None,
            "next": chapter.steps[step.index + 1].key if step.index + 1 < len(chapter.steps) else None,
        }

    @app.get("/api/steps/{chapter_id}/{step_id}/hints/{number}")
    async def get_hint(chapter_id: str, step_id: str, number: int):
        _, step = step_or_404(f"{chapter_id}/{step_id}")
        if not 1 <= number <= len(step.hints):
            raise HTTPException(404, "no such hint")
        values = config.lesson_variables(Settings.load())
        return {"html": lessons.render_markdown(lessons.substitute(step.hints[number - 1], values))}

    @app.post("/api/steps/{chapter_id}/{step_id}/reset")
    async def reset_step(chapter_id: str, step_id: str):
        """Puts the step's files back to how the step begins."""
        chapter, step = step_or_404(f"{chapter_id}/{step_id}")
        values = await asyncio.to_thread(variables, Settings.load())
        for name in step.files:
            content = lessons.learner_file(chapter, step.index, name, "start", values)
            if content is not None:
                workspace.write(name, content)
        return {"files": step.files}

    @app.get("/api/steps/{chapter_id}/{step_id}/solution")
    async def get_solution(chapter_id: str, step_id: str):
        chapter, step = step_or_404(f"{chapter_id}/{step_id}")
        entry = progress.entry(progress.load(), step.key)
        if not entry.get("passed") and entry.get("attempts", 0) < 2:
            raise HTTPException(403, "Try the step and check your work twice before looking at a solution.")
        values = await asyncio.to_thread(variables, Settings.load())
        return {
            "files": {
                name: lessons.learner_file(chapter, step.index, name, "solution", values) or "" for name in step.files
            }
        }

    @app.get("/api/files")
    async def list_files():
        return {"files": workspace.list_files()}

    @app.get("/api/files/{name}")
    async def read_file(name: str):
        try:
            return {"name": name, "content": workspace.read(name)}
        except workspace.WorkspaceError as err:
            raise HTTPException(404, str(err)) from None

    @app.put("/api/files/{name}")
    async def write_file(name: str, body: FileBody):
        try:
            workspace.write(name, body.content)
        except workspace.WorkspaceError as err:
            raise HTTPException(400, str(err)) from None
        return {"name": name}

    # Console --------------------------------------------------------------------

    @app.post("/api/run")
    async def run_command(body: RunRequest):
        settings = Settings.load()
        credential_file = modelaccess.resolve(settings).credential_file.name
        if credential_file in body.command:
            # A Secret is about to be made from the file. For Vertex AI that needs a fresh token.
            problem = await refresh_credential_file(settings)
            if problem:
                raise HTTPException(400, problem)
        try:
            command = await asyncio.to_thread(parse, body.command)
            if command.background and any(job.command.display == command.display for job in jobs.running_background()):
                raise ValueError("That is already running. Stop it with its stop button above the console, then start it again.")
            if command.port and await asyncio.to_thread(port_in_use, command.port):
                if command.port == config.FRONT_DOOR_PORT:
                    raise ValueError(
                        f"Port {command.port} is in use by another program on this machine, so your front door cannot "
                        "listen on it. Stop that program, then start the front door again."
                    )
                raise ValueError(
                    f"Port {command.port} is in use by another program on this machine, so your agent cannot listen on it. "
                    "Open Settings and choose another port for your agent."
                )
            job = await jobs.start(command)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None

        async def events() -> AsyncIterator[dict]:
            yield {"type": "start", "job": job.summary()}
            if command.background:
                # Show the first lines, such as the port the proxy opened, then return. A command that
                # opens a port is ready when the port is open, which takes a proxy a few seconds on GKE.
                # The next command the learner sends is usually a request to that port.
                await _until_ready(job, command.listens)
                # The page shows what the command prints from here on by asking for it, from the
                # position in this summary. Nothing runs between these two lines, so they agree.
                text, _ = job.output_after(0)
                summary = job.summary()
                yield {"type": "out", "data": text}
                yield {"type": "background", "job": summary}
                return
            async for kind_, data in job.stream():
                if kind_ == "out":
                    yield {"type": "out", "data": data}
                else:
                    yield {"type": "exit", "code": data}

        return _ndjson(events())

    @app.get("/api/jobs")
    async def list_jobs():
        return {"jobs": [job.summary() for job in jobs.running_background()]}

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str, after: int | None = None):
        """A command and its output: all of it, or with `after`, what it printed after that position."""
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "no such job")
        text, _ = job.output_after(max(after or 0, 0))
        return {**job.summary(), "output": text[-20000:]}

    @app.delete("/api/jobs/{job_id}")
    async def stop_job(job_id: str):
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "no such job")
        await job.stop()
        return job.summary()

    # Checks and the tutor -------------------------------------------------------

    @app.post("/api/check")
    async def run_check(body: StepRequest):
        chapter, step = step_or_404(body.step)
        if step.is_page:
            raise HTTPException(400, "This page has nothing to check.")
        settings = Settings.load()
        if step.needs_cluster and not settings.cluster:
            raise HTTPException(409, "Set up a cluster first.")
        async with check_lock:
            results = await asyncio.to_thread(checks.run, step.check, settings)
        entry = progress.record_check(step.key, results.passed)
        saved = progress.load()
        if results.passed:
            note_finished(chapter, saved)
        shown = results.as_dicts()
        if step.needs_cluster and not results.passed:
            # The step may have failed for a reason that is not the learner's work. Say that first.
            found = await asyncio.to_thread(health.current, settings, True)
            if not found.ok:
                shown.insert(0, {"label": CLUSTER_WORKS, "ok": False, "detail": f"{found.text()}\n{CLUSTER_TROUBLE}"})
        last_results[step.key] = shown
        remember()
        return {"passed": results.passed, "results": shown, "attempts": entry["attempts"]}

    async def tutor_context(chapter: lessons.Chapter, step: lessons.Step, values: dict[str, str], settings: Settings) -> str:
        views = await asyncio.to_thread(evidence.collect, step) if settings.cluster else {}
        if settings.cluster and step.needs_cluster:
            found = await asyncio.to_thread(health.current, settings, True)
            if not found.ok:
                # First, so the tutor reads it before the views a broken cluster may have left empty.
                views = {"health": f"{found.text()}\n{CLUSTER_TROUBLE}", **views}
        return prompts.build_context(
            chapter_title=chapter.title,
            step_number=step.index + 1,
            step_title=step.title,
            lesson_markdown=lessons.substitute(step.body, values),
            check_results=last_results.get(step.key),
            attempts=progress.entry(progress.load(), step.key).get("attempts", 0),
            files={name: workspace.read_or_empty(name) for name in step.files},
            console=jobs.recent(),
            cluster=views,
        )

    async def ask_tutor(key: str, request_text: str, remember_as: str) -> dict:
        """Asks the tutor model, and keeps a short record of the exchange for follow-up questions."""
        chapter, step = step_or_404(key)
        settings = Settings.load()
        provider = ai.provider_for(settings)
        if not provider:
            raise HTTPException(409, ai.status(settings)["reason"])
        values = await asyncio.to_thread(variables, settings)
        context = await tutor_context(chapter, step, values, settings)
        # The tutor is told what this chapter teaches, and the chapters it builds on.
        taught = [(c.title, lessons.substitute(c.reference, values)) for c in chapter.lineage if c.reference]
        history = conversations.setdefault(step.key, [])
        # Earlier turns first, then the current state and the request together, so that an old
        # answer is never the last thing the model reads before it replies.
        # What the learner typed may hold a credential, pasted into a question or a command.
        request_text, remember_as = redact(request_text), redact(remember_as)
        messages = [*history[-8:], Message("user", f"{context}\n\n{request_text}")]
        try:
            text = await provider.generate(prompts.SYSTEM + "\n" + prompts.reference(taught, settings), _merge(messages))
        except TutorError as err:
            # A service may repeat the key it was sent in its error.
            raise HTTPException(502, redact(str(err))) from None
        text = redact(prompts.clean_answer(text))
        history.append(Message("user", remember_as))
        history.append(Message("tutor", text))
        remember()
        return {"html": lessons.render_markdown(text)}

    def check_summary(key: str) -> str:
        """One line about the latest check, kept in the conversation in place of the full evidence."""
        results = last_results.get(key) or []
        failed = [r["label"] for r in results if not r["ok"]]
        if not results:
            return "I asked for feedback before running the checks."
        if not failed:
            return f"I pressed Check my work. All {len(results)} checks passed."
        return f"I pressed Check my work. {len(failed)} of {len(results)} checks failed. The first failure: {failed[0]}"

    @app.post("/api/tutor/feedback")
    async def tutor_feedback(body: StepRequest):
        return await ask_tutor(body.step, prompts.FEEDBACK_TASK, check_summary(body.step))

    @app.post("/api/tutor/ask")
    async def tutor_ask(body: AskRequest):
        question = body.question.strip()
        if not question:
            raise HTTPException(400, "Ask a question first.")
        return await ask_tutor(body.step, f"The learner asks: {question[:4000]}", question[:4000])

    @app.post("/api/tutor/explain")
    async def tutor_explain(body: ExplainRequest):
        """Asks the tutor about one console command and what the console showed for it."""
        if body.job:
            job = jobs.get(body.job)
            other_command = bool(body.command.strip()) and body.command.strip() != (job.command.display if job else "")
            other_run = bool(body.started) and job is not None and abs(job.started - body.started) > 0.01
            if not job or other_command or other_run:
                raise HTTPException(404, "The console no longer keeps that command's output. Run it again.")
            command = job.command.display
            outcome = "still running" if job.running else f"exit code {job.exit_code}"
            task = prompts.explain_task(command, job.output[-6000:], outcome)
        elif body.command.strip():
            command = body.command.strip()[:500]
            task = prompts.explain_task(command, body.message[:2000], "the console refused to run it")
        else:
            raise HTTPException(400, "Run a command in the console first.")
        return await ask_tutor(body.step, task, f"I asked you to explain this console command: {command}")

    # The cluster's health ---------------------------------------------------------

    @app.get("/api/cluster/health")
    async def cluster_health(fresh: bool = False):
        """Whether the cluster can do its work. The page asks every half minute, and after a command fails."""
        settings = Settings.load()
        current = setup["run"]
        if not settings.cluster or (current and current.running):
            # No cluster yet, or one that is being created or deleted right now.
            return health.Health().as_dict()
        found = await asyncio.to_thread(health.current, settings, fresh)
        return found.as_dict()

    @app.post("/api/cluster/fix")
    async def cluster_fix():
        """Restarts what is broken on a cluster the tutorial created."""
        settings = Settings.load()
        current = setup["run"]
        if not settings.cluster or (current and current.running):
            raise HTTPException(409, "There is no cluster to fix right now.")
        try:
            done = await asyncio.to_thread(health.fix, settings)
        except health.NotAllowed as err:
            raise HTTPException(409, str(err)) from None
        return {"done": done}

    # Setup ----------------------------------------------------------------------

    @app.get("/api/setup/preflight")
    async def setup_preflight(mode: str):
        if mode not in ("kind", "gke"):
            raise HTTPException(400, "unknown setup mode")
        found = await asyncio.to_thread(kind.preflight if mode == "kind" else gke.preflight)
        return {"checks": [vars(check) for check in found], "ok": all(check.ok for check in found)}

    def start_setup(kind_: str, steps: list[SetupStep]) -> StreamingResponse:
        refuse_while_setup_runs()
        # What was learned about the cluster so far is about a cluster that is being replaced or deleted.
        forget_cluster()
        setup["run"] = run = SetupRun(kind_, steps)
        run.start()
        return _ndjson(run.stream())

    def refuse_while_setup_runs() -> None:
        current = setup["run"]
        if current and current.running:
            raise HTTPException(409, "A setup is already running.")

    def forget_cluster() -> None:
        health.forget()
        cluster.forget_pushed_images()

    @app.post("/api/setup/run")
    async def setup_run(body: SetupRequest):
        try:
            if body.mode == "kind":
                steps = kind.steps()
            elif body.mode == "gke":
                steps = gke.steps(body.project, body.location, body.cluster)
            elif body.mode == "existing":
                steps = gke.existing_steps(body.context, body.registry, body.platform)
            else:
                raise HTTPException(400, "unknown setup mode")
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        return start_setup("setup", steps)

    @app.get("/api/setup/events")
    async def setup_events():
        """Replays the current or latest setup run from its beginning, then follows it."""
        if not setup["run"]:
            raise HTTPException(404, "No setup has run.")
        return _ndjson(setup["run"].stream())

    @app.post("/api/setup/teardown")
    async def setup_teardown():
        """Deletes the cluster the tutorial created, then forgets it."""
        settings = Settings.load()
        if settings.cluster == "kind" or (
            not settings.cluster and not settings.gke_cluster and await asyncio.to_thread(local_cluster_left_behind)
        ):
            # Also covers a local setup that stopped partway and left its cluster behind.
            steps = kind.teardown_steps()
        elif settings.cluster == "gke" or (not settings.cluster and settings.gke_cluster):
            # Also covers a GKE setup that stopped partway and left resources behind.
            steps = gke.teardown_steps(settings.gke_project, settings.gke_location, settings.gke_cluster)
        elif settings.cluster == "existing":
            steps = []
        else:
            raise HTTPException(409, "There is no cluster to delete.")

        def forget() -> str:
            current = Settings.load()
            current.cluster = current.registry = current.platform = current.worker_image = ""
            current.gke_project = current.gke_location = current.gke_cluster = ""
            current.save()
            config.KUBECONFIG.unlink(missing_ok=True)
            forget_cluster()
            return "The tutorial no longer points at a cluster. Your files and progress are kept."

        steps.append(SetupStep("Forget the cluster", action=forget))
        # Refuse before anything is stopped: a teardown that cannot start must not end the learner's programs.
        refuse_while_setup_runs()
        await jobs.stop_all()
        return start_setup("teardown", steps)

    return app


# How long a background command gets to print its first lines, and at most to open its port.
FIRST_LINES_SECONDS = 1.5
READY_SECONDS = 12.0


async def _until_ready(job, port: int) -> None:
    """Waits until a background command has opened its port, or ended, or has had its time."""
    waited = 0.0
    while job.running and waited < (READY_SECONDS if port else FIRST_LINES_SECONDS):
        if port and await asyncio.to_thread(port_in_use, port):
            # Open. A moment more, for the line that says so.
            await job.wait(0.2)
            return
        await job.wait(0.1)
        waited += 0.1


def local_cluster_left_behind() -> bool:
    """Whether the tutorial's own local cluster exists on this machine.

    Told by the cluster's container, which carries the tutorial's name. The
    registry's container alone does not count: other local clusters use one of
    the same name.
    """
    return health.KIND_NODE_CONTAINER in kind.left_behind()


def page_version() -> str:
    """Names the page's script as it is on disk now. The page learns it from the script's address."""
    return str(int((config.STATIC_DIR / "app.js").stat().st_mtime))


def _versioned_page() -> str:
    """The page, with its own script and styles named by when they last changed.

    A browser that kept an older copy of either file then fetches the new one,
    so the page never runs with a script from a different version.
    """
    page = (config.STATIC_DIR / "index.html").read_text()
    for name in ("app.js", "style.css", "favicon.png"):
        version = int((config.STATIC_DIR / name).stat().st_mtime)
        page = page.replace(f'"/static/{name}"', f'"/static/{name}?v={version}"')
    return page


def _merge(messages: list[Message]) -> list[Message]:
    """Joins neighbouring messages from the same side, which some model APIs require."""
    merged: list[Message] = []
    for message in messages:
        if merged and merged[-1].role == message.role:
            merged[-1] = Message(message.role, merged[-1].text + "\n\n" + message.text)
        else:
            merged.append(Message(message.role, message.text))
    return merged
