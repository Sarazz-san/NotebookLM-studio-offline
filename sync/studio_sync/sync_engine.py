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


def _library_path(library: Path, file_info: dict[str, Any]) -> Path:
    return library / str(file_info.get("path", "")).replace("/", os.sep)


def _manifest_files_intact(library: Path, artifact: dict[str, Any]) -> bool:
    files = artifact.get("files", [])
    if not files:
        return False
    for file_info in files:
        path = _library_path(library, file_info)
        if not path.is_file():
            return False
        expected = file_info.get("sha256") or ""
        # An empty digest comes from older manifests. The file still counts as
        # present; the next successful write stores the digest measured on disk.
        if expected and _sha256(path) != expected:
            return False
    return True


def _refresh_file_records(library: Path, artifact: dict[str, Any]) -> dict[str, Any]:
    files = []
    changed = False
    for file_info in artifact.get("files", []):
        path = _library_path(library, file_info)
        if not path.is_file():
            return artifact
        digest = _sha256(path)
        size = path.stat().st_size
        updated = dict(file_info)
        if updated.get("sha256") != digest or updated.get("size") != size:
            updated["sha256"] = digest
            updated["size"] = size
            changed = True
        files.append(updated)
    if not changed:
        return artifact
    refreshed = dict(artifact)
    refreshed["files"] = files
    return refreshed


def _merge_notebooks(existing: list[dict[str, Any]], current: list[Notebook]) -> list[dict[str, Any]]:
    order = [item["id"] for item in existing if item.get("id")]
    by_id = {item["id"]: item for item in existing if item.get("id")}
    for notebook in current:
        record = Notebook(notebook.id, notebook.title, f"{slugify(notebook.title)}-{short_id(notebook.id)}").as_dict()
        if notebook.id not in by_id:
            order.append(notebook.id)
        by_id[notebook.id] = record
    return [by_id[notebook_id] for notebook_id in order]


def _reusable(library: Path, old: dict[str, Any] | None, artifact: Artifact, force: bool) -> bool:
    if force or old is None or not _manifest_files_intact(library, old):
        return False
    if artifact.source_updated_at is None:
        return True
    return old.get("source_updated_at") == artifact.source_updated_at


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
             artifact_ids: set[str] | None = None, progress: Any = None,
             known_artifacts: list[Artifact] | None = None) -> int:
        manifest = load_manifest(self.manifest_path)
        notebooks = list(self.source.list_notebooks())
        if notebook_id:
            notebooks = [n for n in notebooks if n.id == notebook_id]
        manifest["notebooks"] = _merge_notebooks(list(manifest.get("notebooks", [])), notebooks)
        previous_by_id = {item["id"]: item for item in manifest.get("artifacts", []) if item.get("id")}
        order = [item["id"] for item in manifest.get("artifacts", []) if item.get("id")]
        merged = dict(previous_by_id)

        def remember(record: dict[str, Any]) -> None:
            artifact_id = record["id"]
            if artifact_id not in merged:
                order.append(artifact_id)
            merged[artifact_id] = record

        for notebook in notebooks:
            try:
                try:
                    candidates = list(self.source.list_artifacts(notebook.id, artifact_type))
                except Exception:
                    if not known_artifacts:
                        raise
                    candidates = []
                if known_artifacts:
                    listed_ids = {artifact.id for artifact in candidates}
                    candidates.extend(
                        artifact for artifact in known_artifacts
                        if artifact.notebook_id == notebook.id and artifact.id not in listed_ids
                    )
                for artifact in candidates:
                    if artifact_ids is not None and artifact.id not in artifact_ids:
                        continue
                    self.stats.discovered += 1
                    self.stats.by_notebook[notebook.title] = self.stats.by_notebook.get(notebook.title, 0) + 1
                    self.stats.by_type[artifact.type] = self.stats.by_type.get(artifact.type, 0) + 1
                    old = previous_by_id.get(artifact.id)
                    try:
                        if old is not None and _reusable(self.library, old, artifact, self.force):
                            remember(_refresh_file_records(self.library, old) if not self.dry_run else old)
                            self.stats.skipped += 1
                            LOG.info("ignoré: %s (%s)", artifact.id, artifact.type)
                            if progress:
                                progress(self.stats)
                            continue
                        remember(self._download_with_retry(notebook, artifact))
                        self.stats.downloaded += 1
                        if progress:
                            progress(self.stats)
                    except Exception as exc:
                        self.stats.failures.append((artifact.id, artifact.type, str(exc)))
                        LOG.error("échec: %s (%s): %s", artifact.id, artifact.type, exc)
                        if old and _manifest_files_intact(self.library, old):
                            remember(_refresh_file_records(self.library, old) if not self.dry_run else old)
                        if progress:
                            progress(self.stats)
            except Exception:
                self.stats.failures.append((notebook.id, "listing", "échec de lecture des artefacts"))
                LOG.error("échec de lecture des artefacts du notebook %s", notebook.id)
        manifest.update({
            "schema_version": 1,
            "synced_at": now_iso(),
            "artifacts": [merged[artifact_id] for artifact_id in order if artifact_id in merged],
        })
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
                stored_hash = actual_hash
            else:
                size = metadata.size
                stored_hash = metadata.sha256
            files.append(ArtifactFile("/".join(relative.parts), metadata.format, size, stored_hash))
        return {"id": artifact.id, "notebook_id": artifact.notebook_id, "type": artifact.type,
                "title": artifact.title, "created_at": artifact.created_at,
                "source_updated_at": artifact.source_updated_at,
                "files": [f.as_dict() for f in files]}
