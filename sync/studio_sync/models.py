from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class ArtifactFile:
    path: str
    format: str
    size: int
    sha256: str

    def as_dict(self) -> dict[str, Any]:
        return {"path": self.path, "format": self.format, "size": self.size, "sha256": self.sha256}


@dataclass(frozen=True)
class Notebook:
    id: str
    title: str
    dir: str

    def as_dict(self) -> dict[str, str]:
        return {"id": self.id, "title": self.title, "dir": self.dir}


@dataclass
class Artifact:
    id: str
    notebook_id: str
    type: str
    title: str
    created_at: str | None
    source_updated_at: str | None
    files: list[ArtifactFile] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "notebook_id": self.notebook_id, "type": self.type,
                "title": self.title, "created_at": self.created_at,
                "source_updated_at": self.source_updated_at,
                "files": [f.as_dict() for f in self.files]}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat()
