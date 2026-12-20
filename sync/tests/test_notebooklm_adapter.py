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


def test_adapter_keeps_artifacts_whose_status_was_not_read():
    unknown = Row("report", artifact_id="unknown", completed=False)
    unknown.status = 0
    pending = Row("quiz", artifact_id="pending", completed=False)
    pending.status = 2
    artifacts = NotebookLMPyAdapter(client=FakeClient([unknown, pending])).list_artifacts("nb")
    assert [artifact.id for artifact in artifacts] == ["unknown"]


def test_adapter_recovers_raw_rows_when_public_listing_fails():
    class Artifacts(FakeArtifacts):
        async def list_with_status(self, notebook_id):
            raise RuntimeError("safe_index drift")

        async def _list_raw(self, notebook_id):
            return [
                ["ready", "Rapport", 2, [], 3],
                "not-a-row",
            ]

    class Notes:
        async def list_mind_maps(self, notebook_id):
            return []

    client = FakeClient([])
    client.artifacts = Artifacts([])
    client.notes = Notes()
    adapter = NotebookLMPyAdapter(client=client)
    artifacts = adapter.list_artifacts("nb")
    assert [(item.id, item.type, item.title) for item in artifacts] == [("ready", "report", "Rapport")]
    assert adapter.last_listing_complete is False


def test_adapter_lists_notebooks_with_one_client_and_keeps_readable_ones():
    class Artifacts(FakeArtifacts):
        async def list(self, notebook_id):
            if notebook_id == "nb-2":
                raise OSError("listing failed")
            return [Row("audio", artifact_id="a-audio")]

    client = FakeClient([])
    client.artifacts = Artifacts([])
    artifacts, failures, incomplete = NotebookLMPyAdapter(client=client).list_artifacts_by_notebook(["nb-1", "nb-2"])
    assert [item.id for item in artifacts["nb-1"]] == ["a-audio"]
    assert artifacts["nb-2"] == []
    assert "listing failed" in failures["nb-2"]
    assert incomplete == ["nb-2"]


def test_adapter_source_updated_falls_back_to_created_at():
    created = datetime(2026, 1, 2, tzinfo=timezone.utc)
    artifact = NotebookLMPyAdapter(client=FakeClient([Row("report", created=created)])).list_artifacts("nb")[0]
    assert artifact.source_updated_at == created.isoformat()


def test_adapter_maps_fantasy_map_and_file():
    rows = [Row("fantasy_map", title="Carte"), Row("file", title="Export", artifact_id="f1")]
    artifacts = NotebookLMPyAdapter(client=FakeClient(rows)).list_artifacts("nb")
    assert [(item.type, item.files[0].path) for item in artifacts] == [
        ("fantasy-map", "Carte.png"),
        ("file", "Export.bin"),
    ]


def test_adapter_downloads_url_backed_artifact(tmp_path):
    class UrlArtifacts(FakeArtifacts):
        async def get(self, notebook_id, artifact_id):
            return self.rows[0]

        async def _download_url(self, url, output_path):
            Path(output_path).write_bytes(b"file-bytes")
            return output_path

    row = Row("file", title="Export")
    row.url = "https://example.test/export.bin"
    adapter = NotebookLMPyAdapter(client=FakeClient([row]))
    adapter._client.artifacts = UrlArtifacts([row])
    artifact = adapter.list_artifacts("nb")[0]
    destination = tmp_path / "export.bin"
    adapter.download_file(artifact, 0, destination)
    assert destination.read_bytes() == b"file-bytes"


def test_adapter_explains_artifact_without_download_path():
    row = Row("fantasy_map", title="Carte")
    adapter = NotebookLMPyAdapter(client=FakeClient([row]))
    artifact = adapter.list_artifacts("nb")[0]
    with pytest.raises(ArtifactDownloadError) as error:
        adapter.download_file(artifact, 0, Path("carte.png"))
    assert "aucun fichier téléchargeable" in str(error.value)


def test_adapter_records_incomplete_listing():
    class Listing:
        items = [Row("report")]
        is_complete = False

    class Artifacts(FakeArtifacts):
        async def list_with_status(self, notebook_id):
            return Listing()

    client = FakeClient([])
    client.artifacts = Artifacts([])
    adapter = NotebookLMPyAdapter(client=client)
    assert [item.id for item in adapter.list_artifacts("nb")] == ["a1"]
    assert adapter.last_listing_complete is False


def test_login_confirms_the_session(monkeypatch):
    calls = {}

    def succeed(command, **kwargs):
        calls["command"] = command
        calls["timeout"] = kwargs.get("timeout")

    class Notebooks:
        async def list(self):
            calls["listed"] = True
            return []

    client = FakeClient([])
    client.notebooks = Notebooks()
    monkeypatch.setattr("studio_sync.adapter.notebooklm_py.subprocess.run", succeed)
    monkeypatch.setenv("STUDIO_SYNC_LOGIN_BROWSER", "chrome")
    NotebookLMPyAdapter(client=client).login()
    assert calls["listed"] is True
    assert calls["timeout"] == 330
    assert calls["command"][-2:] == ["--browser", "chrome"]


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
