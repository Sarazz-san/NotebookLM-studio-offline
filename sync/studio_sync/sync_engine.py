from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .adapter.base import StudioSource
from .models import Artifact, ArtifactFile, Notebook, now_iso

LOG = logging.getLogger("studio_sync")


@dataclass
class SyncStats:
    discovered: int = 0
    downloaded: int = 0
    skipped: int = 0
    failures: list[tuple[str, str, str]] = field(default_factory=list)
    by_notebook: dict[str, int] = field(default_factory=dict)
    by_type: dict[str, int] = field(default_factory=dict)


def slugify(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("- .")
    return value or "notebook"


def short_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", value)[:8] or "unknown"


def safe_filename(value: str, extension: str = "") -> str:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", value).strip(" .") or "artifact"
    return stem + (extension if extension and not stem.lower().endswith(extension.lower()) else "")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_files_intact(library: Path, artifact: dict[str, Any]) -> bool:
    for file_info in artifact.get("files", []):
        path = library / str(file_info.get("path", "")).replace("/", os.sep)
        if not path.is_file() or _sha256(path) != file_info.get("sha256"):
            return False
    return bool(artifact.get("files"))


def load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "synced_at": None, "notebooks": [], "artifacts": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


class SyncEngine:
    def __init__(self, source: StudioSource, library: Path, *, dry_run: bool = False,
                 force: bool = False, delay: float = 1.0, retries: int = 3) -> None:
        self.source, self.library, self.dry_run, self.force = source, library, dry_run, force
        self.delay, self.retries, self.stats = max(0.0, delay), max(0, retries), SyncStats()
        self.manifest_path = library / "manifest.json"

    def sync(self, notebook_id: str | None = None, artifact_type: str | None = None,
             artifact_ids: set[str] | None = None) -> int:
        manifest = load_manifest(self.manifest_path)
        notebooks = list(self.source.list_notebooks())
        if notebook_id:
            notebooks = [n for n in notebooks if n.id == notebook_id]
        manifest["notebooks"] = [
            Notebook(n.id, n.title, f"{slugify(n.title)}-{short_id(n.id)}").as_dict()
            for n in notebooks
        ]
        previous = {(a["id"], a.get("source_updated_at")): a for a in manifest.get("artifacts", [])}
        artifacts: list[dict[str, Any]] = []
        for notebook in notebooks:
            try:
                candidates = self.source.list_artifacts(notebook.id, artifact_type)
                for artifact in candidates:
                    if artifact_ids is not None and artifact.id not in artifact_ids:
                        continue
                    self.stats.discovered += 1
                    self.stats.by_notebook[notebook.title] = self.stats.by_notebook.get(notebook.title, 0) + 1
                    self.stats.by_type[artifact.type] = self.stats.by_type.get(artifact.type, 0) + 1
                    try:
                        old = previous.get((artifact.id, artifact.source_updated_at))
                        if artifact.source_updated_at is None:
                            old = next((item for (aid, _), item in previous.items() if aid == artifact.id), None)
                            if old and not _manifest_files_intact(self.library, old):
                                old = None
                        if old and not self.force:
                            artifacts.append(old)
                            self.stats.skipped += 1
                            LOG.info("ignoré: %s (%s)", artifact.id, artifact.type)
                            continue
                        result = self._download_with_retry(notebook, artifact)
                        artifacts.append(result)
                        self.stats.downloaded += 1
                    except Exception as exc:
                        self.stats.failures.append((artifact.id, artifact.type, str(exc)))
                        LOG.error("échec: %s (%s): %s", artifact.id, artifact.type, exc)
            except Exception:
                self.stats.failures.append((notebook.id, "listing", "échec de lecture des artefacts"))
                LOG.error("échec de lecture des artefacts du notebook %s", notebook.id)
        manifest.update({"schema_version": 1, "synced_at": now_iso(), "artifacts": artifacts})
        if not self.dry_run:
            _atomic_json(self.manifest_path, manifest)
        return len(self.stats.failures)

    def _download_with_retry(self, notebook: Notebook, artifact: Artifact) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                return self._download(notebook, artifact)
            except Exception as exc:
                last_error = exc
                if attempt < self.retries:
                    LOG.warning("nouvel essai %d/%d pour %s après erreur: %s",
                                attempt + 1, self.retries, artifact.id, exc)
                    if self.delay:
                        time.sleep(self.delay)
        assert last_error is not None
        raise last_error

    def _download(self, notebook: Notebook, artifact: Artifact) -> dict[str, Any]:
        notebook_dir = f"{slugify(notebook.title)}-{short_id(notebook.id)}"
        type_dir = self.library / notebook_dir / slugify(artifact.type)
        files: list[ArtifactFile] = []
        for index, metadata in enumerate(artifact.files):
            extension = Path(metadata.path).suffix
            name = safe_filename(Path(metadata.path).stem or artifact.title, extension)
            relative = Path(notebook_dir) / slugify(artifact.type) / name
            destination = self.library / relative
            if not self.dry_run:
                type_dir.mkdir(parents=True, exist_ok=True)
                part = destination.with_name(destination.name + ".part")
                self.source.download_file(artifact, index, part)
                actual_hash = _sha256(part)
                if metadata.sha256 and actual_hash != metadata.sha256:
                    part.unlink(missing_ok=True)
                    raise ValueError(f"sha256 mismatch for {relative}")
                os.replace(part, destination)
                size = destination.stat().st_size
            else:
                size = metadata.size
            files.append(ArtifactFile("/".join(relative.parts), metadata.format, size, metadata.sha256))
        return {"id": artifact.id, "notebook_id": artifact.notebook_id, "type": artifact.type,
                "title": artifact.title, "created_at": artifact.created_at,
                "source_updated_at": artifact.source_updated_at,
                "files": [f.as_dict() for f in files]}
