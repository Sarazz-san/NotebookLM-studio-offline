from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO

from ..models import Artifact, Notebook


class ArtifactDownloadError(RuntimeError):
    """A provider artifact could not be downloaded."""

    def __init__(self, artifact_id: str, artifact_type: str, cause: BaseException) -> None:
        self.artifact_id = artifact_id
        self.type = artifact_type
        self.cause = cause
        super().__init__(f"download failed for {artifact_type} {artifact_id}: {cause}")


class StudioSource(ABC):
    """Provider-neutral interface consumed by the sync engine."""

    @abstractmethod
    def login(self) -> None: ...

    @abstractmethod
    def list_notebooks(self) -> Iterable[Notebook]: ...

    @abstractmethod
    def list_artifacts(self, notebook_id: str, artifact_type: str | None = None) -> Iterable[Artifact]: ...

    @abstractmethod
    def download_file(self, artifact: Artifact, file_index: int, destination: Path) -> None: ...
