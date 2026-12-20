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
            return await self._rows_from_client(client, notebook_id)

        return self._artifacts_from_rows(notebook_id, self._call(operation), artifact_type)

    def list_artifacts_by_notebook(
        self, notebook_ids: list[str],
    ) -> tuple[dict[str, list[Artifact]], dict[str, str], list[str]]:
        """List every notebook with one client, keeping readable notebooks if one fails."""

        async def operation(client: Any) -> Any:
            artifacts: dict[str, list[Artifact]] = {}
            failures: dict[str, str] = {}
            incomplete: list[str] = []
            for notebook_id in notebook_ids:
                try:
                    rows = await self._rows_from_client(client, notebook_id)
                    artifacts[notebook_id] = self._artifacts_from_rows(notebook_id, rows)
                except Exception as exc:
                    if _auth_failure(exc):
                        raise
                    failures[notebook_id] = _short_error(exc)
                    artifacts[notebook_id] = []
                    incomplete.append(notebook_id)
                    continue
                if not self.last_listing_complete:
                    incomplete.append(notebook_id)
            return artifacts, failures, incomplete

        return self._call(operation)

    async def _rows_from_client(self, client: Any, notebook_id: str) -> list[Any]:
        self.last_listing_complete = True
        listing = getattr(client.artifacts, "list_with_status", None)
        try:
            if callable(listing):
                result = await listing(notebook_id)
                self.last_listing_complete = bool(getattr(result, "is_complete", True))
                items = getattr(result, "items", result)
                return list(items)
            listed = getattr(client.artifacts, "list", None)
            if callable(listed):
                return list(await listed(notebook_id))
        except Exception as exc:
            if _auth_failure(exc):
                raise
            recovered = await self._recover_rows(client, notebook_id)
            if recovered is None:
                raise
            return recovered
        raise RuntimeError("Le client NotebookLM ne sait pas lister les artefacts.")

    async def _recover_rows(self, client: Any, notebook_id: str) -> list[Any] | None:
        """Rebuild a listing from raw rows when the public decoder rejects the notebook."""
        raw_list = getattr(client.artifacts, "_list_raw", None)
        if not callable(raw_list):
            return None
        raw_rows = await raw_list(notebook_id)
        recovered: list[Any] = []
        skipped = False
        for row in raw_rows:
            artifact = _decode_studio_row(row)
            if artifact is None:
                skipped = True
                continue
            recovered.append(artifact)
        mind_maps = await _recover_mind_maps(client, notebook_id)
        if mind_maps is None:
            skipped = True
        else:
            recovered.extend(mind_maps)
        self.last_listing_complete = not skipped
        return recovered

    def _artifacts_from_rows(
        self, notebook_id: str, rows: list[Any], artifact_type: str | None = None,
    ) -> list[Artifact]:
        result: list[Artifact] = []
        for row in rows:
            try:
                if not _is_listed(row):
                    continue
                kind = _row_kind(row)
                if artifact_type and kind != _normalise_type(artifact_type):
                    continue
                extension, fmt = _DEFAULTS.get(kind, ("bin", "application/octet-stream"))
                created = _iso(getattr(row, "created_at", None))
                updated = _iso(getattr(row, "last_modified_at", None)) or created
                title = str(getattr(row, "title", "") or "Artefact")
                files = [ArtifactFile(f"{_safe_title(title)}.{extension}", fmt, 0, "")]
                result.append(Artifact(str(row.id), notebook_id, kind, title, created, updated, files))
            except Exception:
                # One unreadable row must not hide the rest of the notebook.
                self.last_listing_complete = False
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


_UNFINISHED_STATUSES = {1, 2, 4, 5, 6, 7}
_TYPE_BY_CODE = {
    1: "audio",
    2: "report",
    3: "video",
    5: "mind-map",
    6: "fantasy-map",
    7: "infographic",
    8: "slide-deck",
    9: "data-table",
    10: "file",
}
_TYPE4_VARIANTS = {1: "flashcards", 2: "quiz", 4: "mind-map"}


class _FallbackRow:
    """Minimal artifact row used when the public decoder rejects a payload."""

    def __init__(self, artifact_id: str, title: str, kind: str, status: int | None,
                 created_at: Any = None, last_modified_at: Any = None, url: str | None = None) -> None:
        self.id = artifact_id
        self.title = title
        self.kind = kind
        self.status = status
        self.created_at = created_at
        self.last_modified_at = last_modified_at
        self.url = url
        self.is_completed = status in {None, 0, 3}


def _is_listed(row: Any) -> bool:
    """Keep finished artifacts, and rows whose status could not be read.

    Status 3 is completed. Status 0 means the status slot was missing or
    unknown, which must not hide an artifact that NotebookLM already returned.
    Explicit pending, processing, failed, suggested, review, and scheduled
    rows stay hidden. Test doubles without a status keep the is_completed flag.
    """
    status = getattr(row, "status", None)
    if isinstance(status, int) and not isinstance(status, bool):
        return status not in _UNFINISHED_STATUSES
    return getattr(row, "is_completed", True) is not False


def _row_kind(row: Any) -> str:
    kind = getattr(row, "kind", None)
    if kind is not None:
        return _normalise_type(kind)
    return _normalise_type(getattr(row, "type", "unknown"))


def _decode_studio_row(row: Any) -> Any | None:
    if not isinstance(row, list) or not row:
        return None
    try:
        from notebooklm._web.rows.artifacts import decode_artifact
        from notebooklm.types import Artifact as PublicArtifact
        return decode_artifact(PublicArtifact, row)
    except Exception:
        return _fallback_studio_row(row)


def _fallback_studio_row(row: list[Any]) -> _FallbackRow | None:
    artifact_id = str(row[0]) if row and row[0] not in (None, "") else ""
    if not artifact_id:
        return None
    title = str(row[1]) if len(row) > 1 and row[1] not in (None, "") else "Artefact"
    type_code = row[2] if len(row) > 2 and isinstance(row[2], int) and not isinstance(row[2], bool) else 0
    status = row[4] if len(row) > 4 and isinstance(row[4], int) and not isinstance(row[4], bool) else None
    variant = _variant_from_raw(row)
    if type_code == 4:
        kind = _TYPE4_VARIANTS.get(variant or -1, "unknown")
    else:
        kind = _TYPE_BY_CODE.get(type_code, "unknown")
    return _FallbackRow(artifact_id, title, kind, status)


def _variant_from_raw(row: list[Any]) -> int | None:
    try:
        from notebooklm._web.rows.artifacts import ArtifactRow
        variant = ArtifactRow(row).variant
    except Exception:
        return None
    return variant if isinstance(variant, int) and not isinstance(variant, bool) else None


async def _recover_mind_maps(client: Any, notebook_id: str) -> list[Any] | None:
    notes = getattr(client, "notes", None)
    getter = getattr(notes, "list_mind_maps", None) if notes is not None else None
    if not callable(getter):
        getter = getattr(client.artifacts, "_list_mind_maps", None)
    if not callable(getter):
        return None
    try:
        rows = await getter(notebook_id)
    except Exception as exc:
        if _auth_failure(exc):
            raise
        return None
    recovered: list[Any] = []
    for row in rows:
        artifact = _decode_mind_map_row(row)
        if artifact is not None:
            recovered.append(artifact)
    return recovered


def _decode_mind_map_row(row: Any) -> Any | None:
    if not isinstance(row, list) or not row:
        return None
    try:
        from notebooklm._web.rows.artifacts import decode_mind_map_artifact
        from notebooklm.types import Artifact as PublicArtifact
        return decode_mind_map_artifact(PublicArtifact, row)
    except Exception:
        pass
    try:
        from notebooklm._web.rows.notes import NoteRow
        note = NoteRow(row)
        if note.is_deleted or not note.id:
            return None
        return _FallbackRow(str(note.id), str(note.title or "Mind map"), "mind-map", 3, note.created_at)
    except Exception:
        artifact_id = str(row[0]) if row[0] not in (None, "") else ""
        if not artifact_id:
            return None
        return _FallbackRow(artifact_id, "Mind map", "mind-map", 3)


def _auth_failure(exc: BaseException) -> bool:
    current: BaseException | None = exc
    while current is not None:
        if type(current).__name__ == "AuthError" or "Authentication expired or invalid" in str(current):
            return True
        if str(current) == "SESSION_EXPIRED":
            return True
        current = current.__cause__ or current.__context__
    return False


def _short_error(exc: BaseException) -> str:
    detail = " ".join(str(exc).split())
    text = f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__
    return text[:280]


def _normalise_type(value: Any) -> str:
    raw = str(getattr(value, "value", value))
    return _TYPE_ALIASES.get(raw, raw)


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value else None)


def _safe_title(value: Any) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in str(value)).strip("-") or "artifact"
