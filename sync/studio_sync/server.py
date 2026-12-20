from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapter.base import StudioSource
from .sync_engine import SyncEngine, load_manifest


class DownloadRequest(BaseModel):
    notebook_id: str
    artifact_ids: list[str] = Field(min_length=1)
    confirm_heavy: bool = False


class AuthStatus(BaseModel):
    authenticated: bool


class SessionExpiredError(RuntimeError):
    pass


class Job:
    def __init__(self, notebook_id: str, artifact_ids: list[str]) -> None:
        self.id = uuid.uuid4().hex
        self.notebook_id = notebook_id
        self.artifact_ids = artifact_ids
        self.state = "queued"
        self.downloaded = 0
        self.total = len(artifact_ids)
        self.error: str | None = None
        self.failures: list[dict[str, str]] = []
        self.lock = threading.Lock()

    def as_dict(self) -> dict[str, Any]:
        with self.lock:
            return {"job_id": self.id, "state": self.state, "total": self.total,
                    "downloaded": self.downloaded, "failures": self.failures, "error": self.error}


class ServerState:
    def __init__(self, source: StudioSource, library: Path, *, delay: float = 1.0, retries: int = 3,
                 cache_seconds: int = 300) -> None:
        self.source, self.library = source, library
        self.delay, self.retries, self.cache_seconds = delay, retries, cache_seconds
        self.cache: tuple[float, list[Any], dict[str, list[Any]]] | None = None
        self.jobs: dict[str, Job] = {}
        self.executor = ThreadPoolExecutor(max_workers=2)

    def listings(self, refresh: bool = False) -> tuple[list[Any], dict[str, list[Any]]]:
        if not refresh and self.cache and time.monotonic() - self.cache[0] < self.cache_seconds:
            return self.cache[1], self.cache[2]
        try:
            notebooks = list(self.source.list_notebooks())
            artifacts = {n.id: list(self.source.list_artifacts(n.id)) for n in notebooks}
        except Exception as exc:
            raise SessionExpiredError from exc
        self.cache = (time.monotonic(), notebooks, artifacts)
        return notebooks, artifacts


def create_app(source: StudioSource, library: Path, *, delay: float = 1.0, retries: int = 3,
               app_origin: str | None = None, app_dist: Path | None = None) -> FastAPI:
    app = FastAPI(title="NotebookLM Studio Offline")
    state = ServerState(source, library, delay=delay, retries=retries)
    app.state.sync = state
    if app_origin:
        from fastapi.middleware.cors import CORSMiddleware
        app.add_middleware(CORSMiddleware, allow_origins=[app_origin], allow_methods=["GET", "POST"],
                           allow_headers=["Content-Type"], allow_credentials=False)

    @app.get("/api/auth/status", response_model=AuthStatus)
    def auth_status() -> AuthStatus:
        try:
            list(state.source.list_notebooks())
        except Exception:
            return AuthStatus(authenticated=False)
        return AuthStatus(authenticated=True)

    @app.post("/api/auth/login", response_model=AuthStatus)
    def auth_login() -> AuthStatus:
        try:
            state.source.login()
            state.cache = None
        except Exception as exc:
            raise HTTPException(502, str(exc)) from exc
        return AuthStatus(authenticated=True)

    @app.post("/api/auth/logout", response_model=AuthStatus)
    def auth_logout() -> AuthStatus:
        logout = getattr(state.source, "logout", None)
        if callable(logout):
            try:
                logout()
            except OSError as exc:
                raise HTTPException(500, f"Impossible de supprimer la session : {exc}") from exc
        state.cache = None
        return AuthStatus(authenticated=False)

    @app.get("/api/notebooks")
    def notebooks(refresh: bool = False) -> list[dict[str, Any]]:
        try:
            rows, by_notebook = state.listings(refresh)
        except SessionExpiredError as exc:
            raise HTTPException(503, "SESSION_EXPIRED") from exc
        manifest = load_manifest(library / "manifest.json")
        downloaded = {a["id"] for a in manifest.get("artifacts", [])
                      if all((library / f["path"].replace("/", "/")).is_file() for f in a.get("files", []))}
        result = []
        for notebook in rows:
            items = by_notebook.get(notebook.id, [])
            counts: dict[str, int] = {}
            for item in items:
                kind = _artifact_type(item)
                counts[kind] = counts.get(kind, 0) + 1
            result.append({"id": notebook.id, "title": notebook.title, "counts": counts,
                           "downloaded": sum(1 for item in items if item.id in downloaded)})
        return result

    @app.get("/api/notebooks/{notebook_id}/artifacts")
    def artifacts(notebook_id: str, refresh: bool = False) -> list[dict[str, Any]]:
        try:
            notebooks_rows, by_notebook = state.listings(refresh)
        except SessionExpiredError as exc:
            raise HTTPException(503, "SESSION_EXPIRED") from exc
        if not any(n.id == notebook_id for n in notebooks_rows):
            raise HTTPException(404, "Notebook introuvable")
        manifest = {a["id"]: a for a in load_manifest(library / "manifest.json").get("artifacts", [])}
        result = []
        for item in by_notebook.get(notebook_id, []):
            saved = manifest.get(item.id)
            downloaded = bool(saved and all((library / f["path"]).is_file() for f in saved.get("files", [])))
            result.append({"id": item.id, "type": _artifact_type(item), "title": item.title,
                           "created_at": item.created_at, "source_updated_at": item.source_updated_at,
                           "size": sum(f.size for f in item.files) if item.files else None,
                           "files": saved.get("files", []) if downloaded and saved else [],
                           "state": "downloaded" if downloaded else "remote"})
        return result

    @app.post("/api/artifacts/download", status_code=202)
    def download(request: DownloadRequest) -> dict[str, str]:
        try:
            _, by_notebook = state.listings()
        except SessionExpiredError as exc:
            raise HTTPException(503, "SESSION_EXPIRED") from exc
        items = {item.id: item for item in by_notebook.get(request.notebook_id, [])}
        selected = [items[item_id] for item_id in request.artifact_ids if item_id in items]
        if len(selected) != len(request.artifact_ids):
            raise HTTPException(404, "Un artefact demandé est introuvable")
        if any(_artifact_type(item) in {"audio", "video"} for item in selected) and not request.confirm_heavy:
            raise HTTPException(400, "confirm_heavy=true est requis pour audio/vidéo")
        job = Job(request.notebook_id, request.artifact_ids)
        state.jobs[job.id] = job
        state.executor.submit(_run_job, state, job)
        return {"job_id": job.id}

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str) -> dict[str, Any]:
        job = state.jobs.get(job_id)
        if not job:
            raise HTTPException(404, "Job introuvable")
        return job.as_dict()

    @app.get("/api/manifest")
    def manifest() -> dict[str, Any]:
        return load_manifest(library / "manifest.json")

    @app.get("/library/{file_path:path}")
    def library_file(file_path: str) -> FileResponse:
        root = library.resolve()
        candidate = (root / file_path).resolve()
        if root not in candidate.parents or not candidate.is_file():
            raise HTTPException(404, "Fichier introuvable")
        return FileResponse(candidate)

    if app_dist and app_dist.is_dir():
        app.mount("/", StaticFiles(directory=app_dist, html=True), name="app")

    return app


def _run_job(state: ServerState, job: Job) -> None:
    with job.lock:
        job.state = "running"
    engine = SyncEngine(state.source, state.library, delay=state.delay, retries=state.retries)
    try:
        failures = engine.sync(notebook_id=job.notebook_id, artifact_ids=set(job.artifact_ids))
    except Exception as exc:
        with job.lock:
            job.failures = [{"id": job.notebook_id, "type": "job", "cause": str(exc)}]
            job.state = "failed"
            job.error = str(exc)
        return
    with job.lock:
        job.downloaded = engine.stats.downloaded
        job.failures = [{"id": i, "type": t, "cause": c} for i, t, c in engine.stats.failures]
        job.state = "failed" if failures else "completed"
        job.error = "Des artefacts n'ont pas pu être téléchargés." if failures else None


def _artifact_type(item: Any) -> str:
    kind = getattr(item, "type", getattr(item, "kind", "unknown"))
    return str(getattr(kind, "value", kind)).replace("_", "-")
