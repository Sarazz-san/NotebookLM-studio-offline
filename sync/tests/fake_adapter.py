from pathlib import Path
from studio_sync.adapter.base import StudioSource
from studio_sync.models import Artifact, Notebook


class FakeAdapter(StudioSource):
    def __init__(self, payload: bytes = b"hello"):
        import hashlib
        self.payload = payload
        self.notebook = Notebook("nb-123", "Test / Notebook", "")
        self.artifact = Artifact("a-1", self.notebook.id, "report", "Report", "2026-01-01T00:00:00Z", "v1", [])
        digest = hashlib.sha256(payload).hexdigest()
        from studio_sync.models import ArtifactFile
        self.artifact.files = [ArtifactFile("report.md", "text/markdown", len(payload), digest)]
        self.downloads = 0

    def login(self): pass
    def list_notebooks(self): return [self.notebook]
    def list_artifacts(self, notebook_id, artifact_type=None):
        return [self.artifact] if not artifact_type or artifact_type == "report" else []
    def download_file(self, artifact, file_index, destination: Path):
        self.downloads += 1
        destination.write_bytes(self.payload)
