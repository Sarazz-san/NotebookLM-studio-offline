from datetime import datetime, timezone
from pathlib import Path
import sys
import types

import pytest

from studio_sync.adapter.base import ArtifactDownloadError
from studio_sync.adapter.notebooklm_py import NotebookLMPyAdapter


class Row:
    def __init__(self, kind, title="A/B", *, updated=None, created=None, completed=True, artifact_id="a1"):
        self.id, self.kind, self.title = artifact_id, kind, title
        self.created_at, self.last_modified_at = created, updated
        self.is_completed = completed


class FakeArtifacts:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    async def list(self, notebook_id):
        return self.rows

    async def download_slide_deck(self, notebook_id, output_path, artifact_id, output_format="pdf"):
        self.calls.append(("slide", output_format))
        Path(output_path).write_bytes(b"pdf")

    async def download_report(self, notebook_id, output_path, artifact_id):
        self.calls.append(("report", None))
        Path(output_path).write_bytes(b"report")


class FakeClient:
    def __init__(self, rows):
        self.artifacts = FakeArtifacts(rows)


def test_adapter_maps_types_and_formats():
    rows = [Row("slide_deck"), Row("mind_map"), Row("data_table"), Row("report")]
    artifacts = NotebookLMPyAdapter(client=FakeClient(rows)).list_artifacts("nb")
    assert [(a.type, a.files[0].path.rsplit(".", 1)[1]) for a in artifacts] == [
        ("slide-deck", "pdf"), ("mind-map", "json"), ("data-table", "csv"), ("report", "md")
    ]
    destination = Path("slide.pdf")
    NotebookLMPyAdapter(client=FakeClient([rows[0]])).download_file(artifacts[0], 0, destination)
    assert destination.read_bytes() == b"pdf"
    destination.unlink()


def test_adapter_lists_only_completed_artifacts():
    rows = [Row("report", artifact_id="ready"), Row("quiz", artifact_id="pending", completed=False)]
    artifacts = NotebookLMPyAdapter(client=FakeClient(rows)).list_artifacts("nb")
    assert [artifact.id for artifact in artifacts] == ["ready"]


def test_adapter_source_updated_falls_back_to_created_at():
    created = datetime(2026, 1, 2, tzinfo=timezone.utc)
    artifact = NotebookLMPyAdapter(client=FakeClient([Row("report", created=created)])).list_artifacts("nb")[0]
    assert artifact.source_updated_at == created.isoformat()


def test_adapter_wraps_non_downloadable_artifact():
    adapter = NotebookLMPyAdapter(client=FakeClient([Row("report")]))
    artifact = adapter.list_artifacts("nb")[0]
    adapter._client.artifacts.download_report = None
    with pytest.raises(ArtifactDownloadError) as error:
        adapter.download_file(artifact, 0, Path("missing.md"))
    assert error.value.artifact_id == "a1"
    assert error.value.type == "report"


def test_real_client_uses_native_default_profile_and_keepalive(monkeypatch):
    captured = {}

    class Context:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    class Client:
        @classmethod
        def from_storage(cls, *, path=None, profile=None, keepalive=None):
            captured.update(path=path, profile=profile, keepalive=keepalive)
            return Context()

    monkeypatch.setitem(sys.modules, "notebooklm", types.SimpleNamespace(NotebookLMClient=Client))
    adapter = NotebookLMPyAdapter()
    adapter._run(lambda: adapter._with_real_client(lambda client: _done()))
    assert captured == {"path": None, "profile": "default", "keepalive": 600.0}


async def _done():
    return None
