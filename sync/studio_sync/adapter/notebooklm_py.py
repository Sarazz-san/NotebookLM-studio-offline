from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..models import Artifact, ArtifactFile, Notebook
from .base import ArtifactDownloadError, StudioSource

_TYPE_ALIASES = {
    "slide_deck": "slide-deck", "slide-deck": "slide-deck",
    "mind_map": "mind-map", "mind-map": "mind-map",
    "data_table": "data-table", "data-table": "data-table",
    "fantasy_map": "fantasy-map", "fantasy-map": "fantasy-map",
}
_DEFAULTS = {
    "audio": ("m4a", "audio/mp4"),
    "video": ("mp4", "video/mp4"),
    "slide-deck": ("pdf", "application/pdf"),
    "infographic": ("png", "image/png"),
    "fantasy-map": ("png", "image/png"),
    "mind-map": ("json", "application/json"),
    "quiz": ("json", "application/json"),
    "flashcards": ("json", "application/json"),
    "data-table": ("csv", "text/csv"),
    "report": ("md", "text/markdown"),
    "file": ("bin", "application/octet-stream"),
    "unknown": ("bin", "application/octet-stream"),
}
_DOWNLOAD_METHODS = {
    "audio": "download_audio",
    "video": "download_video",
    "slide-deck": "download_slide_deck",
    "infographic": "download_infographic",
    "mind-map": "download_mind_map",
    "quiz": "download_quiz",
    "flashcards": "download_flashcards",
    "data-table": "download_data_table",
    "report": "download_report",
}
_LOGIN_BROWSERS = {"chromium", "chrome", "msedge"}
_BROWSER_BINARIES = {
    "chrome": ("google-chrome", "google-chrome-stable", "chrome"),
    "chromium": ("chromium", "chromium-browser"),
    "msedge": ("msedge", "microsoft-edge", "microsoft-edge-stable"),
}


class NotebookLMPyAdapter(StudioSource):
    """Synchronous bridge over notebooklm-py's async NotebookLMClient API."""

    def __init__(self, session_dir: Path | None = None, client: Any | None = None,
                 profile: str | None = None) -> None:
        self._session_dir, self._client = session_dir, client
        # Keep the library's native profile layout.  A custom profile remains
        # available for installations that explicitly select one.
        self._profile = profile or os.environ.get("STUDIO_SYNC_PROFILE") or "default"
        self.last_listing_complete = True
        self.incomplete_notebooks: list[str] = []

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
        browser = _login_browser()
        command.extend(["login", "--browser", browser])
        try:
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=330)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                "La connexion NotebookLM a dépassé le délai. Terminez la connexion Google "
                "dans la fenêtre du navigateur, puis réessayez."
            ) from exc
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
        try:
            self.list_notebooks()
        except Exception as exc:
            raise RuntimeError(
                "La fenêtre de connexion s'est fermée, mais la session NotebookLM n'est pas utilisable. "
                "Reconnectez-vous et attendez la fin de l'identification Google."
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
            listing = getattr(client.artifacts, "list_with_status", None)
            if callable(listing):
                result = await listing(notebook_id)
                self.last_listing_complete = bool(getattr(result, "is_complete", True))
                return list(getattr(result, "items", result))
            self.last_listing_complete = True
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
        output_format = Path(artifact.files[file_index].path).suffix.removeprefix(".")

        async def operation(client: Any) -> Any:
            if method_name:
                method = getattr(client.artifacts, method_name, None)
                if method is None or not callable(method):
                    raise AttributeError(f"client.artifacts.{method_name} is unavailable")
                kwargs = {"output_format": output_format} if artifact.type in {"slide-deck", "quiz", "flashcards"} else {}
                return await method(artifact.notebook_id, str(destination), artifact.id, **kwargs)
            return await _download_by_url(client, artifact, destination)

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


async def _download_by_url(client: Any, artifact: Artifact, destination: Path) -> str:
    getter = getattr(client.artifacts, "get", None)
    row = await getter(artifact.notebook_id, artifact.id) if callable(getter) else None
    url = _artifact_url(row)
    if not url:
        raise ArtifactDownloadError(
            artifact.id,
            artifact.type,
            ValueError(
                "NotebookLM a listé cet artefact, mais n'a fourni aucun fichier téléchargeable pour ce type."
            ),
        )
    downloader = getattr(client.artifacts, "_download_url", None) or getattr(client.artifacts, "_download_to_path", None)
    if not callable(downloader):
        raise ArtifactDownloadError(
            artifact.id,
            artifact.type,
            ValueError("Le client NotebookLM ne peut pas transférer ce fichier."),
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    return await downloader(url, str(destination))


def _artifact_url(row: Any) -> str | None:
    if row is None:
        return None
    direct = getattr(row, "url", None)
    if isinstance(direct, str) and direct.startswith(("http://", "https://")):
        return direct
    for media in getattr(row, "media_urls", ()) or ():
        url = getattr(media, "url", None)
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            return url
    for collection in (getattr(row, "infographics", ()) or (), getattr(row, "slides", ()) or ()):
        for item in collection:
            url = getattr(item, "image_url", None)
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                return url
    return None


def _login_browser() -> str:
    configured = os.environ.get("STUDIO_SYNC_LOGIN_BROWSER")
    if configured:
        if configured not in _LOGIN_BROWSERS:
            raise RuntimeError(
                "Navigateur de connexion non pris en charge : "
                f"{configured}. Utilisez chromium, chrome ou msedge via STUDIO_SYNC_LOGIN_BROWSER."
            )
        return configured
    order = ("msedge", "chrome", "chromium") if os.name == "nt" else ("chrome", "chromium", "msedge")
    for name in order:
        if any(shutil.which(binary) for binary in _BROWSER_BINARIES[name]):
            return name
    return "msedge" if os.name == "nt" else "chrome"


def _normalise_type(value: Any) -> str:
    raw = str(getattr(value, "value", value))
    return _TYPE_ALIASES.get(raw, raw)


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value else None)


def _safe_title(value: Any) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in str(value)).strip("-") or "artifact"
