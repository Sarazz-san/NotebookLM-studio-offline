from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapter.base import StudioSource
from .adapter.notebooklm_py import _DEFAULTS
from .models import Artifact, ArtifactFile
from .sync_engine import SyncEngine, load_manifest


class ShownArtifact(BaseModel):
    id: str
    type: str = "unknown"
    title: str = "Artefact"


class DownloadRequest(BaseModel):
    notebook_id: str
    artifact_ids: list[str] = Field(min_length=1)
    confirm_heavy: bool = False
    artifacts: list[ShownArtifact] = Field(default_factory=list)


class AuthStatus(BaseModel):
    authenticated: bool


class SessionExpiredError(RuntimeError):
    pass


class Job:
    def __init__(self, notebook_id: str, artifact_ids: list[str], artifacts: list[Any] | None = None) -> None:
        self.id = uuid.uuid4().hex
        self.notebook_id = notebook_id
        self.artifact_ids = artifact_ids
        self.artifacts = list(artifacts or [])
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
        self.cache: tuple[float, list[Any], dict[str, list[Any]], tuple[str, ...], dict[str, str]] | None = None
        self.jobs: dict[str, Job] = {}
        self.executor = ThreadPoolExecutor(max_workers=2)
        self.incomplete_notebooks: tuple[str, ...] = ()
        self.listing_failures: dict[str, str] = {}
        self.known_artifacts: dict[str, dict[str, Any]] = {}
        self.catalog_lock = threading.Lock()

    def remember_artifacts(self, notebook_id: str, items: list[Any]) -> None:
        """Keep the last non-empty listing so a later empty read cannot hide it."""
        if not items:
            return
        self.known_artifacts[notebook_id] = {str(item.id): item for item in items}

    def resolve_artifacts(self, notebook_id: str, artifact_ids: list[str],
                          shown: list[ShownArtifact] | None = None) -> list[Any]:
        wanted = [str(artifact_id) for artifact_id in artifact_ids]
        known = dict(self.known_artifacts.get(notebook_id, {}))
        hints = {str(item.id): item for item in shown or []}
        missing = [artifact_id for artifact_id in wanted if artifact_id not in known]
        if missing:
            try:
                listed = self.artifacts_for(notebook_id, refresh=True)
                self.remember_artifacts(notebook_id, listed)
                known.update(self.known_artifacts.get(notebook_id, {}))
            except Exception as exc:
                if isinstance(exc, SessionExpiredError) or _session_expired(exc):
                    raise
                # The page already named these artifacts. A failed reread must
                # not turn a visible artifact into "introuvable".
                if any(artifact_id not in hints for artifact_id in missing):
                    raise
        resolved = []
        for artifact_id in wanted:
            if artifact_id in known:
                resolved.append(known[artifact_id])
            elif artifact_id in hints:
                resolved.append(_artifact_from_shown(notebook_id, hints[artifact_id]))
        return resolved

    def listings(self, refresh: bool = False) -> tuple[list[Any], dict[str, list[Any]]]:
        if not refresh and self.cache and time.monotonic() - self.cache[0] < self.cache_seconds:
            self.incomplete_notebooks = self.cache[3]
            self.listing_failures = dict(self.cache[4])
            return self.cache[1], self.cache[2]
        try:
            notebooks = list(self.source.list_notebooks())
        except Exception as exc:
            if _session_expired(exc):
                raise SessionExpiredError from exc
            raise
        artifacts, incomplete, failures = self._read_artifacts(notebooks)
        self.incomplete_notebooks = tuple(incomplete)
        self.listing_failures = failures
        self.cache = (time.monotonic(), notebooks, artifacts, self.incomplete_notebooks, dict(failures))
        for notebook_id, items in artifacts.items():
            if notebook_id not in failures:
                self.remember_artifacts(notebook_id, items)
        return notebooks, artifacts

    def artifacts_for(self, notebook_id: str, refresh: bool = False) -> list[Any]:
        """List one notebook without rereading every other notebook's artifacts."""
        if not refresh and self.cache and time.monotonic() - self.cache[0] < self.cache_seconds:
            if notebook_id in self.cache[2] and notebook_id not in self.cache[4]:
                self.incomplete_notebooks = self.cache[3]
                self.listing_failures = dict(self.cache[4])
                return list(self.cache[2][notebook_id])
        try:
            items = list(self.source.list_artifacts(notebook_id))
        except Exception as exc:
            if _session_expired(exc):
                raise SessionExpiredError from exc
            raise
        incomplete = getattr(self.source, "last_listing_complete", True) is False
        self.remember_artifacts(notebook_id, items)
        if self.cache:
            cached_notebooks, cached_artifacts, cached_incomplete, cached_failures = (
                self.cache[1], dict(self.cache[2]), list(self.cache[3]), dict(self.cache[4])
            )
            cached_artifacts[notebook_id] = items
            cached_failures.pop(notebook_id, None)
            cached_incomplete = [item for item in cached_incomplete if item != notebook_id]
            if incomplete:
                cached_incomplete.append(notebook_id)
            self.incomplete_notebooks = tuple(cached_incomplete)
            self.listing_failures = cached_failures
            self.cache = (self.cache[0], cached_notebooks, cached_artifacts, self.incomplete_notebooks, cached_failures)
        else:
            self.incomplete_notebooks = (notebook_id,) if incomplete else ()
            self.listing_failures = {}
        return items

    def _read_artifacts(self, notebooks: list[Any]) -> tuple[dict[str, list[Any]], list[str], dict[str, str]]:
        notebook_ids = [notebook.id for notebook in notebooks]
        batch = getattr(self.source, "list_artifacts_by_notebook", None)
        if callable(batch):
            try:
                artifacts, failures, incomplete = batch(notebook_ids)
            except Exception as exc:
                if _session_expired(exc):
                    raise SessionExpiredError from exc
                raise
            return artifacts, list(incomplete), dict(failures)
        artifacts: dict[str, list[Any]] = {}
        incomplete: list[str] = []
        failures: dict[str, str] = {}
        for notebook in notebooks:
            try:
                artifacts[notebook.id] = list(self.source.list_artifacts(notebook.id))
            except Exception as exc:
                if _session_expired(exc):
                    raise SessionExpiredError from exc
                # One unreadable notebook must not hide the rest of the account.
                artifacts[notebook.id] = []
                failures[notebook.id] = str(exc)
                incomplete.append(notebook.id)
                continue
            if getattr(self.source, "last_listing_complete", True) is False:
                incomplete.append(notebook.id)
        return artifacts, incomplete, failures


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
    def notebooks(response: Response, refresh: bool = False) -> list[dict[str, Any]]:
        try:
            rows, by_notebook = state.listings(refresh)
        except SessionExpiredError:
            response.headers["X-Studio-Catalog"] = "local"
            return _local_notebooks(library)
        except Exception as exc:
            if _local_notebooks(library):
                response.headers["X-Studio-Catalog"] = "local"
                return _local_notebooks(library)
            raise HTTPException(502, f"Catalogue NotebookLM indisponible : {exc}") from exc
        response.headers["X-Studio-Catalog"] = "remote"
        if state.incomplete_notebooks:
            response.headers["X-Studio-Catalog-Complete"] = "false"
        manifest = load_manifest(library / "manifest.json")
        downloaded = {a["id"] for a in manifest.get("artifacts", []) if _files_present(library, a)}
        result = []
        for notebook in rows:
            items = by_notebook.get(notebook.id, [])
            counts: dict[str, int] = {}
            for item in items:
                kind = _artifact_type(item)
                counts[kind] = counts.get(kind, 0) + 1
            entry = {"id": notebook.id, "title": notebook.title, "counts": counts,
                     "downloaded": sum(1 for item in items if item.id in downloaded)}
            failure = state.listing_failures.get(notebook.id)
            if failure:
                entry["artifacts_unavailable"] = True
                entry["listing_error"] = failure
            result.append(entry)
        seen = {item["id"] for item in result}
        for local in _local_notebooks(library):
            if local["id"] not in seen:
                result.append(local)
        return result

    @app.get("/api/notebooks/{notebook_id}/artifacts")
    def artifacts(notebook_id: str, response: Response, refresh: bool = False) -> list[dict[str, Any]]:
        try:
            notebooks_rows = list(state.source.list_notebooks())
        except Exception as exc:
            local = _local_artifacts(library, notebook_id)
            if local is not None:
                response.headers["X-Studio-Catalog"] = "local"
                return local
            if isinstance(exc, SessionExpiredError) or _session_expired(exc):
                raise HTTPException(503, "SESSION_EXPIRED") from exc
            raise HTTPException(502, f"Catalogue NotebookLM indisponible : {exc}") from exc
        if not any(n.id == notebook_id for n in notebooks_rows):
            local = _local_artifacts(library, notebook_id)
            if local is None:
                raise HTTPException(404, "Notebook introuvable")
            response.headers["X-Studio-Catalog"] = "local"
            return local
        try:
            items = state.artifacts_for(notebook_id, refresh)
        except Exception as exc:
            local = _local_artifacts(library, notebook_id)
            if local is not None:
                response.headers["X-Studio-Catalog"] = "local"
                return local
            if isinstance(exc, SessionExpiredError) or _session_expired(exc):
                raise HTTPException(503, "SESSION_EXPIRED") from exc
            raise HTTPException(502, f"Les artefacts de ce notebook n'ont pas pu être lus : {exc}") from exc
        response.headers["X-Studio-Catalog"] = "remote"
        if notebook_id in state.incomplete_notebooks:
            response.headers["X-Studio-Catalog-Complete"] = "false"
        manifest = {a["id"]: a for a in load_manifest(library / "manifest.json").get("artifacts", [])}
        result = []
        for item in items:
            saved = manifest.get(item.id)
            downloaded = bool(saved and _files_present(library, saved))
            result.append({"id": item.id, "type": _artifact_type(item), "title": item.title,
                           "created_at": item.created_at, "source_updated_at": item.source_updated_at,
                           "size": sum(f.get("size", 0) for f in saved.get("files", [])) if downloaded and saved else (sum(f.size for f in item.files) if item.files else None),
                           "files": saved.get("files", []) if downloaded and saved else [],
                           "state": "downloaded" if downloaded else "remote"})
        seen = {item["id"] for item in result}
        for local in _local_artifacts(library, notebook_id) or []:
            if local["id"] not in seen and local["state"] == "downloaded":
                result.append(local)
        return result

    @app.post("/api/artifacts/download", status_code=202)
    def download(request: DownloadRequest) -> dict[str, str]:
        try:
            list(state.source.list_notebooks())
            selected = state.resolve_artifacts(request.notebook_id, request.artifact_ids, request.artifacts)
        except Exception as exc:
            if isinstance(exc, SessionExpiredError) or _session_expired(exc):
                raise HTTPException(503, "SESSION_EXPIRED") from exc
            raise HTTPException(502, f"Catalogue NotebookLM indisponible : {exc}") from exc
        if len(selected) != len(request.artifact_ids):
            raise HTTPException(404, "Un artefact demandé est introuvable")
        if any(_artifact_type(item) in {"audio", "video"} for item in selected) and not request.confirm_heavy:
            raise HTTPException(400, "confirm_heavy=true est requis pour audio/vidéo")
        job = Job(request.notebook_id, request.artifact_ids, selected)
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

    def progress(stats: Any) -> None:
        with job.lock:
            job.downloaded = stats.downloaded + stats.skipped

    try:
        failures = engine.sync(
            notebook_id=job.notebook_id,
            artifact_ids=set(job.artifact_ids),
            known_artifacts=job.artifacts,
            progress=progress,
        )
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


def _artifact_from_shown(notebook_id: str, shown: ShownArtifact) -> Artifact:
    kind = str(shown.type or "unknown").replace("_", "-")
    title = str(shown.title or "Artefact")
    extension, fmt = _DEFAULTS.get(kind, ("bin", "application/octet-stream"))
    return Artifact(str(shown.id), notebook_id, kind, title, None, None,
                    [ArtifactFile(f"{title}.{extension}", fmt, 0, "")])


def _artifact_type(item: Any) -> str:
    kind = getattr(item, "type", getattr(item, "kind", "unknown"))
    return str(getattr(kind, "value", kind)).replace("_", "-")


def _session_expired(exc: BaseException) -> bool:
    current: BaseException | None = exc
    while current is not None:
        if str(current) == "SESSION_EXPIRED" or type(current).__name__ == "AuthError":
            return True
        current = current.__cause__ or current.__context__
    return False


def _files_present(library: Path, artifact: dict[str, Any]) -> bool:
    files = artifact.get("files", [])
    return bool(files) and all((library / str(item.get("path", ""))).is_file() for item in files)


def _local_notebooks(library: Path) -> list[dict[str, Any]]:
    manifest = load_manifest(library / "manifest.json")
    grouped: dict[str, list[dict[str, Any]]] = {}
    for artifact in manifest.get("artifacts", []):
        grouped.setdefault(str(artifact.get("notebook_id", "")), []).append(artifact)
    result = []
    for notebook in manifest.get("notebooks", []):
        items = grouped.get(str(notebook.get("id", "")), [])
        counts: dict[str, int] = {}
        downloaded = 0
        for item in items:
            kind = str(item.get("type", "unknown")).replace("_", "-")
            counts[kind] = counts.get(kind, 0) + 1
            if _files_present(library, item):
                downloaded += 1
        result.append({"id": notebook.get("id"), "title": notebook.get("title"), "counts": counts, "downloaded": downloaded})
    return result


def _local_artifacts(library: Path, notebook_id: str) -> list[dict[str, Any]] | None:
    manifest = load_manifest(library / "manifest.json")
    if not any(str(notebook.get("id")) == notebook_id for notebook in manifest.get("notebooks", [])):
        return None
    result = []
    for item in manifest.get("artifacts", []):
        if str(item.get("notebook_id")) != notebook_id:
            continue
        downloaded = _files_present(library, item)
        files = item.get("files", []) if downloaded else []
        result.append({
            "id": item.get("id"),
            "type": str(item.get("type", "unknown")).replace("_", "-"),
            "title": item.get("title"),
            "created_at": item.get("created_at"),
            "source_updated_at": item.get("source_updated_at"),
            "size": sum(int(file.get("size") or 0) for file in files) or None,
            "files": files,
            "state": "downloaded" if downloaded else "remote",
        })
    return result
