import json
from pathlib import Path

from studio_sync.models import Artifact, ArtifactFile, Notebook
from studio_sync.sync_engine import SyncEngine
from .fake_adapter import FakeAdapter


class _TwoNotebooks:
    def __init__(self):
        import hashlib
        payload = b"hello"
        digest = hashlib.sha256(payload).hexdigest()
        self.payload = payload
        self.notebooks = [Notebook("nb-1", "First", ""), Notebook("nb-2", "Second", "")]
        self.artifacts = {
            "nb-1": Artifact("a-1", "nb-1", "report", "R1", None, "v1",
                             [ArtifactFile("r1.md", "text/markdown", 5, digest)]),
            "nb-2": Artifact("a-2", "nb-2", "report", "R2", None, "v1",
                             [ArtifactFile("r2.md", "text/markdown", 5, digest)]),
        }

    def login(self):
        pass

    def list_notebooks(self):
        return self.notebooks

    def list_artifacts(self, notebook_id, artifact_type=None):
        artifact = self.artifacts[notebook_id]
        if artifact_type and artifact.type != artifact_type:
            return []
        return [artifact]

    def download_file(self, artifact, file_index, destination: Path):
        destination.write_bytes(self.payload)


def test_sync_writes_manifest_and_files(tmp_path):
    adapter = FakeAdapter()
    assert SyncEngine(adapter, tmp_path).sync() == 0
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["schema_version"] == 1
    assert manifest["artifacts"][0]["files"][0]["path"].endswith("/report.md")
    assert adapter.downloads == 1


def test_incremental_uses_id_and_source_timestamp(tmp_path):
    adapter = FakeAdapter()
    SyncEngine(adapter, tmp_path).sync()
    SyncEngine(adapter, tmp_path).sync()
    assert adapter.downloads == 1


def test_failure_does_not_abort_other_artifacts(tmp_path):
    adapter = FakeAdapter()
    from studio_sync.models import Artifact, ArtifactFile
    import hashlib
    second = Artifact("a-2", adapter.notebook.id, "report", "Second", None, "v1", [
        ArtifactFile("second.md", "text/markdown", 5, hashlib.sha256(b"hello").hexdigest())
    ])
    adapter.list_artifacts = lambda notebook_id, artifact_type=None: [adapter.artifact, second]
    original = adapter.download_file
    successful = []
    def fail(artifact, index, destination):
        if artifact.id == "a-1":
            raise OSError("network")
        successful.append(artifact.id)
        original(artifact, index, destination)
    adapter.download_file = fail
    assert SyncEngine(adapter, tmp_path).sync() == 1
    assert successful == ["a-2"]
    adapter.download_file = original


def test_orphan_part_is_replaced(tmp_path):
    adapter = FakeAdapter()
    target = tmp_path / "Test-Notebook-nb123" / "report" / "report.md"
    target.parent.mkdir(parents=True)
    target.with_name(target.name + ".part").write_bytes(b"stale")
    assert SyncEngine(adapter, tmp_path).sync() == 0
    assert target.read_bytes() == b"hello"


def test_source_update_redownloads(tmp_path):
    adapter = FakeAdapter()
    SyncEngine(adapter, tmp_path).sync()
    adapter.artifact.source_updated_at = "v2"
    assert SyncEngine(adapter, tmp_path).sync() == 0
    assert adapter.downloads == 2


def test_missing_source_timestamp_uses_intact_file_and_force(tmp_path):
    adapter = FakeAdapter()
    adapter.artifact.source_updated_at = None
    SyncEngine(adapter, tmp_path).sync()
    SyncEngine(adapter, tmp_path).sync()
    assert adapter.downloads == 1
    SyncEngine(adapter, tmp_path, force=True).sync()
    assert adapter.downloads == 2


def test_stats_report_download_and_skip(tmp_path):
    adapter = FakeAdapter()
    engine = SyncEngine(adapter, tmp_path, delay=0)
    engine.sync()
    assert engine.stats.discovered == 1
    assert engine.stats.downloaded == 1
    engine.sync()
    assert engine.stats.skipped == 1


def test_sync_downloads_a_known_artifact_missing_from_a_later_listing(tmp_path):
    adapter = FakeAdapter()
    known = adapter.artifact
    adapter.list_artifacts = lambda notebook_id, artifact_type=None: []
    engine = SyncEngine(adapter, tmp_path, delay=0)
    assert engine.sync(notebook_id=adapter.notebook.id, artifact_ids={known.id}, known_artifacts=[known]) == 0
    assert adapter.downloads == 1
    assert (tmp_path / "manifest.json").is_file()


def test_partial_sync_keeps_artifacts_from_other_notebooks(tmp_path):
    adapter = _TwoNotebooks()
    assert SyncEngine(adapter, tmp_path, delay=0).sync() == 0
    assert SyncEngine(adapter, tmp_path, delay=0).sync(notebook_id="nb-1", artifact_ids={"a-1"}) == 0
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert [item["id"] for item in manifest["notebooks"]] == ["nb-1", "nb-2"]
    assert [item["id"] for item in manifest["artifacts"]] == ["a-1", "a-2"]
    assert (tmp_path / manifest["artifacts"][1]["files"][0]["path"]).is_file()


def test_failed_update_keeps_previous_artifact(tmp_path):
    adapter = FakeAdapter()
    assert SyncEngine(adapter, tmp_path, delay=0).sync() == 0
    adapter.artifact.source_updated_at = "v2"

    def boom(artifact, index, destination):
        raise OSError("network")

    adapter.download_file = boom
    assert SyncEngine(adapter, tmp_path, delay=0, retries=0).sync() == 1
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert [item["id"] for item in manifest["artifacts"]] == ["a-1"]
    assert manifest["artifacts"][0]["source_updated_at"] == "v1"
    saved = tmp_path / manifest["artifacts"][0]["files"][0]["path"]
    assert saved.read_bytes() == b"hello"


def test_download_records_hash_and_size_from_disk(tmp_path):
    import hashlib
    adapter = FakeAdapter()
    adapter.artifact.files = [ArtifactFile("report.md", "text/markdown", 0, "")]
    assert SyncEngine(adapter, tmp_path, delay=0).sync() == 0
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    recorded = manifest["artifacts"][0]["files"][0]
    assert recorded["sha256"] == hashlib.sha256(b"hello").hexdigest()
    assert recorded["size"] == 5


def test_missing_timestamp_repairs_empty_hash_without_redownload(tmp_path):
    import hashlib
    adapter = FakeAdapter()
    adapter.artifact.source_updated_at = None
    adapter.artifact.files = [ArtifactFile("report.md", "text/markdown", 0, "")]
    SyncEngine(adapter, tmp_path, delay=0).sync()
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["artifacts"][0]["files"][0]["sha256"] = ""
    manifest_path.write_text(json.dumps(manifest))
    SyncEngine(adapter, tmp_path, delay=0).sync()
    repaired = json.loads(manifest_path.read_text())
    assert adapter.downloads == 1
    assert repaired["artifacts"][0]["files"][0]["sha256"] == hashlib.sha256(b"hello").hexdigest()


def test_same_timestamp_redownloads_when_file_is_missing(tmp_path):
    adapter = FakeAdapter()
    SyncEngine(adapter, tmp_path, delay=0).sync()
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    (tmp_path / manifest["artifacts"][0]["files"][0]["path"]).unlink()
    SyncEngine(adapter, tmp_path, delay=0).sync()
    assert adapter.downloads == 2
    restored = json.loads((tmp_path / "manifest.json").read_text())
    assert (tmp_path / restored["artifacts"][0]["files"][0]["path"]).read_bytes() == b"hello"


def test_retry_recovers_after_transient_failure(tmp_path):
    adapter = FakeAdapter()
    original = adapter.download_file
    attempts = {"count": 0}

    def flaky(artifact, index, destination):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise OSError("temporary")
        original(artifact, index, destination)

    adapter.download_file = flaky
    engine = SyncEngine(adapter, tmp_path, delay=0, retries=1)
    assert engine.sync() == 0
    assert attempts["count"] == 2
