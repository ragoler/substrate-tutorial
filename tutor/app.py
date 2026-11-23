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
import secrets
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, checks, cluster, config, evidence, lessons, progress, workspace
from .ai import Message, TutorError, prompts
from .config import Settings
from .runner import JobManager, parse
from .setup import Step as SetupStep
from .setup import gke, kind, run_steps

SESSION_COOKIE = "tutor_session"
_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
_NOT_SIGNED_IN = """<!doctype html><title>Agent Substrate Tutorial</title>
<body style="font-family: sans-serif; margin: 4rem">
<h1>Agent Substrate Tutorial</h1>
<p>Open the link that <code>./start.sh</code> printed in your terminal. It carries the key for this session.</p>
</body>"""


class RunRequest(BaseModel):
    command: str


class FileBody(BaseModel):
    content: str


class StepRequest(BaseModel):
    step: str


class AskRequest(BaseModel):
    step: str
    question: str


class SettingsRequest(BaseModel):
    gemini_api_key: str | None = None
    tutor_provider: str | None = None
    tutor_model: str | None = None
    tutor_base_url: str | None = None
    tutor_api_key: str | None = None
    tutor_vertex_project: str | None = None
    tutor_vertex_location: str | None = None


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


def create_app(token: str | None = None, allowed_hosts: set[str] | None = None) -> FastAPI:
    """Builds the application. allowed_hosts lists the Host header values to accept."""
    token = token or secrets.token_urlsafe(24)
    chapter = lessons.load_chapter()
    jobs = JobManager()
    check_lock = asyncio.Lock()
    setup_lock = asyncio.Lock()
    last_results: dict[str, list[dict]] = {}
    conversations: dict[str, list[Message]] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await jobs.stop_all()

    app = FastAPI(title="Agent Substrate Tutorial", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.token = token
    app.state.jobs = jobs

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Only this machine may talk to the runner, and only pages it served.
        host = request.headers.get("host", "")
        if allowed_hosts is not None and host not in allowed_hosts:
            return JSONResponse({"detail": "unexpected Host header"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and allowed_hosts is not None and origin.split("://", 1)[-1] not in allowed_hosts:
            return JSONResponse({"detail": "unexpected Origin header"}, status_code=403)
        if request.url.path.startswith("/api/"):
            supplied = request.cookies.get(SESSION_COOKIE, "")
            if not secrets.compare_digest(supplied, token):
                return JSONResponse({"detail": "not signed in"}, status_code=401)
        response = await call_next(request)
        # The page loads nothing from other sites and runs no inline script.
        response.headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.get("/")
    async def index(request: Request, token: str = ""):
        if token:
            if not secrets.compare_digest(token, app.state.token):
                return HTMLResponse(_NOT_SIGNED_IN, status_code=401)
            response = RedirectResponse("/", status_code=303)
            response.set_cookie(SESSION_COOKIE, app.state.token, httponly=True, samesite="strict")
            return response
        if not secrets.compare_digest(request.cookies.get(SESSION_COOKIE, ""), app.state.token):
            return HTMLResponse(_NOT_SIGNED_IN, status_code=401)
        return FileResponse(config.STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")

    # State ---------------------------------------------------------------------

    def variables(settings: Settings) -> dict[str, str]:
        registry = settings.registry or config.KIND_REGISTRY
        images = {tag: cluster.pushed_image(tag, registry) or "" for tag in ("v1", "v2")} if settings.cluster else {}
        return config.lesson_variables(settings, images)

    def step_or_404(step_id: str) -> lessons.Step:
        try:
            return chapter.step(step_id)
        except KeyError:
            raise HTTPException(404, "no such step") from None

    @app.get("/api/state")
    async def state():
        settings = Settings.load()
        saved = progress.load()
        return {
            "cluster": {
                "mode": settings.cluster,
                "registry": settings.registry,
                "platform": settings.platform,
                "gke_project": settings.gke_project,
                "gke_location": settings.gke_location,
                "gke_cluster": settings.gke_cluster,
            },
            "substrate_version": config.SUBSTRATE_VERSION,
            "chapter": {
                "id": chapter.id,
                "title": chapter.title,
                "steps": [
                    {
                        "id": s.id,
                        "title": s.title,
                        "part": s.part,
                        "summary": s.summary,
                        "passed": saved["steps"].get(s.id, {}).get("passed", False),
                    }
                    for s in chapter.steps
                ],
            },
            "current": saved.get("current") or chapter.steps[0].id,
            "tutor": ai.status(settings),
            "settings": {
                "has_gemini_key": bool(config.gemini_api_key()),
                "tutor_provider": settings.tutor_provider,
                "tutor_model": settings.tutor_model,
                "tutor_base_url": settings.tutor_base_url,
                "tutor_vertex_project": settings.tutor_vertex_project,
                "tutor_vertex_location": settings.tutor_vertex_location,
                "has_tutor_key": bool(ai.openai_key()),
            },
        }

    @app.post("/api/settings")
    async def save_settings(body: SettingsRequest):
        settings = Settings.load()
        if body.gemini_api_key is not None and body.gemini_api_key.strip():
            config.save_gemini_api_key(body.gemini_api_key)
        if body.tutor_api_key is not None and body.tutor_api_key.strip():
            config.STATE_DIR.mkdir(parents=True, exist_ok=True)
            path = ai.tutor_key_file()
            path.touch(mode=0o600, exist_ok=True)
            path.chmod(0o600)
            path.write_text(body.tutor_api_key.strip())
        if body.tutor_provider is not None:
            if body.tutor_provider not in ("gemini", "openai-compatible", "none"):
                raise HTTPException(400, "unknown tutor provider")
            settings.tutor_provider = body.tutor_provider
        for name in ("tutor_model", "tutor_base_url", "tutor_vertex_project", "tutor_vertex_location"):
            value = getattr(body, name)
            if value is not None:
                setattr(settings, name, value.strip())
        if not settings.tutor_model:
            settings.tutor_model = config.DEFAULT_GEMINI_MODEL
        settings.save()
        return await state()

    # Steps and files -----------------------------------------------------------

    @app.get("/api/steps/{step_id}")
    async def get_step(step_id: str):
        step = step_or_404(step_id)
        settings = Settings.load()
        values = await asyncio.to_thread(variables, settings)
        for name in step.files:
            content = lessons.learner_file(chapter, step.index, name, "start", values)
            if content is not None:
                workspace.ensure(name, content)
        progress.set_current(step.id)
        entry = progress.load()["steps"].get(step.id, {})
        return {
            "id": step.id,
            "number": step.index + 1,
            "total": len(chapter.steps),
            "title": step.title,
            "part": step.part,
            "html": lessons.render(step, values),
            "files": step.files,
            "hints": len(step.hints),
            "needs_cluster": step.needs_cluster,
            "passed": entry.get("passed", False),
            "attempts": entry.get("attempts", 0),
            "results": last_results.get(step.id),
            "previous": chapter.steps[step.index - 1].id if step.index else None,
            "next": chapter.steps[step.index + 1].id if step.index + 1 < len(chapter.steps) else None,
        }

    @app.get("/api/steps/{step_id}/hints/{number}")
    async def get_hint(step_id: str, number: int):
        step = step_or_404(step_id)
        if not 1 <= number <= len(step.hints):
            raise HTTPException(404, "no such hint")
        values = config.lesson_variables(Settings.load())
        return {"html": lessons.render_markdown(lessons.substitute(step.hints[number - 1], values))}

    @app.post("/api/steps/{step_id}/reset")
    async def reset_step(step_id: str):
        """Puts the step's files back to how the step begins."""
        step = step_or_404(step_id)
        values = await asyncio.to_thread(variables, Settings.load())
        for name in step.files:
            content = lessons.learner_file(chapter, step.index, name, "start", values)
            if content is not None:
                workspace.write(name, content)
        return {"files": step.files}

    @app.get("/api/steps/{step_id}/solution")
    async def get_solution(step_id: str):
        step = step_or_404(step_id)
        entry = progress.load()["steps"].get(step.id, {})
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
        try:
            command = parse(body.command)
            job = await jobs.start(command)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None

        async def events() -> AsyncIterator[dict]:
            yield {"type": "start", "job": job.summary()}
            if command.background:
                # Show the first lines, such as the port the proxy opened, then return.
                await job.wait(1.5)
                yield {"type": "out", "data": job.output}
                yield {"type": "background", "job": job.summary()}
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
    async def get_job(job_id: str):
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "no such job")
        return {**job.summary(), "output": job.output[-20000:]}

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
        step = step_or_404(body.step)
        settings = Settings.load()
        if step.needs_cluster and not settings.cluster:
            raise HTTPException(409, "Set up a cluster first.")
        async with check_lock:
            results = await asyncio.to_thread(checks.run, step.check, settings)
        entry = progress.record_check(step.id, results.passed)
        last_results[step.id] = results.as_dicts()
        return {"passed": results.passed, "results": results.as_dicts(), "attempts": entry["attempts"]}

    async def tutor_context(step: lessons.Step, settings: Settings) -> str:
        values = await asyncio.to_thread(variables, settings)
        views = await asyncio.to_thread(evidence.collect, step) if settings.cluster else {}
        return prompts.build_context(
            step_number=step.index + 1,
            step_title=step.title,
            lesson_markdown=lessons.substitute(step.body, values),
            check_results=last_results.get(step.id),
            attempts=progress.load()["steps"].get(step.id, {}).get("attempts", 0),
            files={name: workspace.read_or_empty(name) for name in step.files},
            console=jobs.recent(),
            cluster=views,
        )

    async def ask_tutor(step: lessons.Step, request_text: str, remember_as: str | None) -> dict:
        settings = Settings.load()
        provider = ai.provider_for(settings)
        if not provider:
            raise HTTPException(409, ai.status(settings)["reason"])
        context = await tutor_context(step, settings)
        history = conversations.setdefault(step.id, [])
        messages = [Message("user", context), *history[-8:], Message("user", request_text)]
        try:
            text = await provider.generate(prompts.SYSTEM + "\n" + prompts.REFERENCE, _merge(messages))
        except TutorError as err:
            raise HTTPException(502, str(err)) from None
        if remember_as:
            history.append(Message("user", remember_as))
        history.append(Message("tutor", text))
        return {"html": lessons.render_markdown(text)}

    @app.post("/api/tutor/feedback")
    async def tutor_feedback(body: StepRequest):
        return await ask_tutor(step_or_404(body.step), prompts.FEEDBACK_TASK, None)

    @app.post("/api/tutor/ask")
    async def tutor_ask(body: AskRequest):
        question = body.question.strip()
        if not question:
            raise HTTPException(400, "Ask a question first.")
        return await ask_tutor(step_or_404(body.step), question[:4000], question[:4000])

    # Setup ----------------------------------------------------------------------

    @app.get("/api/setup/preflight")
    async def setup_preflight(mode: str):
        if mode not in ("kind", "gke"):
            raise HTTPException(400, "unknown setup mode")
        found = await asyncio.to_thread(kind.preflight if mode == "kind" else gke.preflight)
        return {"checks": [vars(check) for check in found], "ok": all(check.ok for check in found)}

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
        if setup_lock.locked():
            raise HTTPException(409, "A setup is already running.")

        async def events() -> AsyncIterator[dict]:
            async with setup_lock:
                async for event in run_steps(steps):
                    yield event

        return _ndjson(events())

    @app.post("/api/setup/teardown")
    async def setup_teardown():
        """Deletes the cluster the tutorial created, then forgets it."""
        settings = Settings.load()
        if settings.cluster == "kind":
            steps = kind.teardown_steps()
        elif settings.cluster == "gke":
            steps = gke.teardown_steps(settings.gke_project, settings.gke_location, settings.gke_cluster)
        elif settings.cluster == "existing":
            steps = []
        else:
            raise HTTPException(409, "There is no cluster to delete.")
        if setup_lock.locked():
            raise HTTPException(409, "A setup is already running.")

        def forget() -> str:
            current = Settings.load()
            current.cluster = current.registry = current.platform = current.worker_image = ""
            current.gke_project = current.gke_location = current.gke_cluster = ""
            current.save()
            config.KUBECONFIG.unlink(missing_ok=True)
            return "The tutorial no longer points at a cluster. Your files and progress are kept."

        steps.append(SetupStep("Forget the cluster", action=forget))

        async def events() -> AsyncIterator[dict]:
            async with setup_lock:
                await jobs.stop_all()
                async for event in run_steps(steps):
                    yield event

        return _ndjson(events())

    return app


def _merge(messages: list[Message]) -> list[Message]:
    """Joins neighbouring messages from the same side, which some model APIs require."""
    merged: list[Message] = []
    for message in messages:
        if merged and merged[-1].role == message.role:
            merged[-1] = Message(message.role, merged[-1].text + "\n\n" + message.text)
        else:
            merged.append(Message(message.role, message.text))
    return merged
