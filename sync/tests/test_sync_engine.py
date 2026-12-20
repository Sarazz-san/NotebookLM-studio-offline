import json
from studio_sync.sync_engine import SyncEngine
from .fake_adapter import FakeAdapter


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
