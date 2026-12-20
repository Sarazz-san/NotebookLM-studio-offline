from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..models import Artifact, ArtifactFile, Notebook
from .base import ArtifactDownloadError, StudioSource

_TYPE_ALIASES = {"slide_deck": "slide-deck", "slide-deck": "slide-deck", "mind_map": "mind-map", "mind-map": "mind-map", "data_table": "data-table", "data-table": "data-table"}
_DEFAULTS = {"audio": ("m4a", "audio/mp4"), "video": ("mp4", "video/mp4"), "slide-deck": ("pdf", "application/pdf"), "infographic": ("png", "image/png"), "mind-map": ("json", "application/json"), "quiz": ("json", "application/json"), "flashcards": ("json", "application/json"), "data-table": ("csv", "text/csv"), "report": ("md", "text/markdown")}
_DOWNLOAD_METHODS = {"audio": "download_audio", "video": "download_video", "slide-deck": "download_slide_deck", "infographic": "download_infographic", "mind-map": "download_mind_map", "quiz": "download_quiz", "flashcards": "download_flashcards", "data-table": "download_data_table", "report": "download_report"}


class NotebookLMPyAdapter(StudioSource):
    """Synchronous bridge over notebooklm-py's async NotebookLMClient API."""

    def __init__(self, session_dir: Path | None = None, client: Any | None = None,
                 profile: str | None = None) -> None:
        self._session_dir, self._client = session_dir, client
        # Keep the library's native profile layout.  A custom profile remains
        # available for installations that explicitly select one.
        self._profile = profile or os.environ.get("STUDIO_SYNC_PROFILE") or "default"

    def _run(self, operation: Callable[[], Awaitable[Any]]) -> Any:
        return asyncio.run(operation())

    async def _with_real_client(self, operation: Callable[[Any], Awaitable[Any]]) -> Any:
        from notebooklm import NotebookLMClient  # lazy import by design
        options: dict[str, Any] = {
            "profile": self._profile,
            # notebooklm-py rotates the session cookies while the client is
            # alive and persists them back to the native profile.
            "keepalive": 600.0,
        }
        if self._session_dir:
            options["path"] = str(self._session_dir)
        context = NotebookLMClient.from_storage(**options)
        async with context as client:
            return await operation(client)

    def _call(self, operation: Callable[[Any], Awaitable[Any]]) -> Any:
        try:
            if self._client is not None:
                return self._run(lambda: operation(self._client))
            return self._run(lambda: self._with_real_client(operation))
        except Exception as exc:
            if type(exc).__name__ == "AuthError" or "Authentication expired or invalid" in str(exc):
                raise RuntimeError("SESSION_EXPIRED") from None
            raise

    def login(self) -> None:
        storage = self._session_dir
        # The CLI and the API must resolve the same native profile.
        command = [sys.executable, "-m", "notebooklm", "--profile", self._profile]
        if storage:
            storage.parent.mkdir(parents=True, exist_ok=True)
            command.extend(["--storage", str(storage)])
        # Use a browser installed on the machine rather than bundled Chromium.
        # The browser can be overridden for another desktop environment.
        browser = os.environ.get("STUDIO_SYNC_LOGIN_BROWSER")
        if not browser:
            browser = "msedge" if os.name == "nt" else "chrome"
        if browser not in {"chromium", "chrome", "msedge"}:
            raise RuntimeError(
                "Navigateur de connexion non pris en charge : "
                f"{browser}. Utilisez chromium, chrome ou msedge via STUDIO_SYNC_LOGIN_BROWSER."
            )
        command.extend(["login", "--browser", browser])
        try:
            result = subprocess.run(command, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as exc:
            details = (exc.stderr or exc.stdout or "").strip()
            if details:
                details = details[-1800:]
            raise RuntimeError(
                "Échec de la connexion NotebookLM. Vérifiez qu'un navigateur de bureau "
                "compatible est installé et que l'extra navigateur est présent avec "
                "`pip install -e \".\\sync[browser]\"`. Aucun Chromium bundled n'est requis ; "
                "le navigateur système est sélectionné via STUDIO_SYNC_LOGIN_BROWSER."
                + (f"\nDétail : {details}" if details else "")
            ) from exc

    def logout(self) -> None:
        """Remove the native NotebookLM session used by this adapter."""
        storage = self._session_dir or (Path.home() / ".notebooklm" / "profiles" / self._profile / "storage_state.json")
        if storage.is_file():
            storage.unlink()

    def list_notebooks(self) -> list[Notebook]:
        async def operation(client: Any) -> Any:
            return await client.notebooks.list()
        return [Notebook(str(row.id), str(row.title), "") for row in self._call(operation)]

    def list_artifacts(self, notebook_id: str, artifact_type: str | None = None) -> list[Artifact]:
        async def operation(client: Any) -> Any:
            return await client.artifacts.list(notebook_id)
        result: list[Artifact] = []
        for row in self._call(operation):
            # notebooklm-py rows expose is_completed. Test doubles without that
            # attribute stay visible so the adapter contract remains unchanged.
            if getattr(row, "is_completed", True) is False:
                continue
            kind = _normalise_type(getattr(row, "kind", getattr(row, "type", "unknown")))
            if artifact_type and kind != _normalise_type(artifact_type):
                continue
            extension, fmt = _DEFAULTS.get(kind, ("bin", "application/octet-stream"))
            created = _iso(getattr(row, "created_at", None))
            updated = _iso(getattr(row, "last_modified_at", None)) or created
            files = [ArtifactFile(f"{_safe_title(row.title)}.{extension}", fmt, 0, "")]
            result.append(Artifact(str(row.id), notebook_id, kind, str(row.title), created, updated, files))
        return result

    def download_file(self, artifact: Artifact, file_index: int, destination: Path) -> None:
        method_name = _DOWNLOAD_METHODS.get(artifact.type)
        if method_name is None:
            raise ArtifactDownloadError(artifact.id, artifact.type, ValueError("unsupported artifact type"))
        output_format = Path(artifact.files[file_index].path).suffix.removeprefix(".")

        async def operation(client: Any) -> Any:
            method = getattr(client.artifacts, method_name, None)
            if method is None or not callable(method):
                raise AttributeError(f"client.artifacts.{method_name} is unavailable")
            kwargs = {"output_format": output_format} if artifact.type in {"slide-deck", "quiz", "flashcards"} else {}
            return await method(artifact.notebook_id, str(destination), artifact.id, **kwargs)

        try:
            result = self._call(operation)
            if result and str(result) != str(destination) and not destination.exists():
                destination.write_bytes(Path(result).read_bytes())
            if not destination.exists():
                raise IOError("provider returned without creating the destination file")
        except BaseException as exc:
            if isinstance(exc, ArtifactDownloadError):
                raise
            raise ArtifactDownloadError(artifact.id, artifact.type, exc) from exc


def _normalise_type(value: Any) -> str:
    return _TYPE_ALIASES.get(str(getattr(value, "value", value)), str(getattr(value, "value", value)))


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value else None)


def _safe_title(value: Any) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in str(value)).strip("-") or "artifact"
