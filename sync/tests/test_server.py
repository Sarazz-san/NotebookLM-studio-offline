import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from studio_sync.models import Artifact, ArtifactFile
from studio_sync.server import create_app
from .fake_adapter import FakeAdapter


def test_server_lists_artifacts_and_manifest(tmp_path):
    source = FakeAdapter()
    client = TestClient(create_app(source, tmp_path, delay=0))
    response = client.get("/api/notebooks")
    assert response.status_code == 200
    assert response.headers["X-Studio-Catalog"] == "remote"
    assert response.json()[0]["counts"] == {"report": 1}
    response = client.get(f"/api/notebooks/{source.notebook.id}/artifacts")
    assert response.json()[0]["state"] == "remote"
    assert client.get("/api/manifest").json()["artifacts"] == []


def test_server_rejects_library_path_traversal(tmp_path):
    client = TestClient(create_app(FakeAdapter(), tmp_path))
    assert client.get("/library/../manifest.json").status_code == 404


def test_download_keeps_artifacts_from_other_notebooks(tmp_path):
    from .test_sync_engine import _TwoNotebooks

    source = _TwoNotebooks()
    client = TestClient(create_app(source, tmp_path, delay=0, retries=0))
    for notebook_id, artifact_id in (("nb-1", "a-1"), ("nb-2", "a-2")):
        response = client.post("/api/artifacts/download", json={
            "notebook_id": notebook_id, "artifact_ids": [artifact_id],
        })
        assert response.status_code == 202
        job_id = response.json()["job_id"]
        job = client.get(f"/api/jobs/{job_id}").json()
        for _ in range(50):
            if job["state"] in {"completed", "failed"}:
                break
            time.sleep(0.02)
            job = client.get(f"/api/jobs/{job_id}").json()
        assert job["state"] == "completed"
        assert job["downloaded"] == 1
    manifest = client.get("/api/manifest").json()
    assert [item["id"] for item in manifest["artifacts"]] == ["a-1", "a-2"]
    listed = client.get("/api/notebooks/nb-2/artifacts").json()
    assert listed[0]["state"] == "downloaded"


def test_local_library_is_readable_without_session(tmp_path):
    report = tmp_path / "Cours-nb1" / "report" / "notes.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Notes\n", encoding="utf-8")
    (tmp_path / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "synced_at": "2026-12-20T00:00:00+00:00",
        "notebooks": [{"id": "nb-1", "title": "Cours", "dir": "Cours-nb1"}],
        "artifacts": [{
            "id": "a-1", "notebook_id": "nb-1", "type": "report", "title": "Notes",
            "created_at": None, "source_updated_at": "v1",
            "files": [{"path": "Cours-nb1/report/notes.md", "format": "text/markdown", "size": 8, "sha256": "abc"}],
        }],
    }), encoding="utf-8")

    class Offline(FakeAdapter):
        def list_notebooks(self):
            raise RuntimeError("SESSION_EXPIRED")

    client = TestClient(create_app(Offline(), tmp_path, delay=0))
    notebooks = client.get("/api/notebooks")
    assert notebooks.status_code == 200
    assert notebooks.headers["X-Studio-Catalog"] == "local"
    assert notebooks.json()[0]["title"] == "Cours"
    assert notebooks.json()[0]["downloaded"] == 1
    artifacts = client.get("/api/notebooks/nb-1/artifacts")
    assert artifacts.json()[0]["state"] == "downloaded"
    assert client.get("/library/Cours-nb1/report/notes.md").text == "# Notes\n"
    denied = client.post("/api/artifacts/download", json={"notebook_id": "nb-1", "artifact_ids": ["a-1"]})
    assert denied.status_code == 503
    assert denied.json()["detail"] == "SESSION_EXPIRED"


def test_remote_catalog_keeps_local_notebooks_missing_from_google(tmp_path):
    report = tmp_path / "Archive-nb9" / "report" / "old.md"
    report.parent.mkdir(parents=True)
    report.write_text("archive", encoding="utf-8")
    (tmp_path / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "notebooks": [{"id": "nb-9", "title": "Archive", "dir": "Archive-nb9"}],
        "artifacts": [{
            "id": "old-1", "notebook_id": "nb-9", "type": "report", "title": "Ancien rapport",
            "files": [{"path": "Archive-nb9/report/old.md", "format": "text/markdown", "size": 7, "sha256": "x"}],
        }],
    }), encoding="utf-8")
    client = TestClient(create_app(FakeAdapter(), tmp_path, delay=0))
    notebooks = client.get("/api/notebooks").json()
    assert {item["id"] for item in notebooks} == {"nb-123", "nb-9"}
    archived = client.get("/api/notebooks/nb-9/artifacts")
    assert archived.status_code == 200
    assert archived.headers["X-Studio-Catalog"] == "local"
    assert archived.json()[0]["state"] == "downloaded"
    assert archived.json()[0]["title"] == "Ancien rapport"


def test_provider_error_is_not_reported_as_expired_session(tmp_path):
    class Broken(FakeAdapter):
        def list_notebooks(self):
            raise OSError("network down")

    client = TestClient(create_app(Broken(), tmp_path, delay=0))
    response = client.get("/api/notebooks")
    assert response.status_code == 502
    assert "SESSION_EXPIRED" not in response.text


def test_one_unreadable_notebook_does_not_hide_the_others(tmp_path):
    class Partial(FakeAdapter):
        def list_notebooks(self):
            return [self.notebook, Notebook("nb-2", "Second", "")]

        def list_artifacts(self, notebook_id, artifact_type=None):
            if notebook_id == "nb-2":
                raise OSError("listing failed")
            return super().list_artifacts(notebook_id, artifact_type)

    from studio_sync.models import Notebook
    client = TestClient(create_app(Partial(), tmp_path, delay=0))
    response = client.get("/api/notebooks")
    assert response.status_code == 200
    payload = {item["id"]: item for item in response.json()}
    assert set(payload) == {"nb-123", "nb-2"}
    assert payload["nb-123"]["counts"] == {"report": 1}
    assert payload["nb-2"]["artifacts_unavailable"] is True
    assert "listing failed" in payload["nb-2"]["listing_error"]
    assert response.headers["X-Studio-Catalog-Complete"] == "false"
    opened = client.get("/api/notebooks/nb-123/artifacts?refresh=true")
    assert opened.status_code == 200
    assert opened.json()[0]["id"] == "a-1"
    failed = client.get("/api/notebooks/nb-2/artifacts?refresh=true")
    assert failed.status_code == 502
    assert "listing failed" in failed.json()["detail"]


def test_download_uses_the_listing_already_shown(tmp_path):
    class Flaky(FakeAdapter):
        def __init__(self):
            super().__init__()
            self.artifact_calls = 0

        def list_artifacts(self, notebook_id, artifact_type=None):
            self.artifact_calls += 1
            if self.artifact_calls > 1:
                return []
            return super().list_artifacts(notebook_id, artifact_type)

    source = Flaky()
    client = TestClient(create_app(source, tmp_path, delay=0, retries=0))
    listed = client.get(f"/api/notebooks/{source.notebook.id}/artifacts?refresh=true")
    assert listed.json()[0]["id"] == "a-1"
    response = client.post("/api/artifacts/download", json={
        "notebook_id": source.notebook.id, "artifact_ids": ["a-1"],
    })
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()
    for _ in range(50):
        if job["state"] in {"completed", "failed"}:
            break
        time.sleep(0.02)
        job = client.get(f"/api/jobs/{job_id}").json()
    assert job["state"] == "completed"
    assert job["downloaded"] == 1
    saved = client.get(f"/api/notebooks/{source.notebook.id}/artifacts").json()
    assert saved[0]["state"] == "downloaded"


def test_download_uses_artifacts_named_by_the_page(tmp_path):
    class Empty(FakeAdapter):
        def list_artifacts(self, notebook_id, artifact_type=None):
            return []

    source = Empty()
    client = TestClient(create_app(source, tmp_path, delay=0, retries=0))
    missing = client.post("/api/artifacts/download", json={
        "notebook_id": source.notebook.id, "artifact_ids": ["a-1"],
    })
    assert missing.status_code == 404
    response = client.post("/api/artifacts/download", json={
        "notebook_id": source.notebook.id,
        "artifact_ids": ["a-1"],
        "artifacts": [{"id": "a-1", "type": "report", "title": "Report"}],
    })
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()
    for _ in range(50):
        if job["state"] in {"completed", "failed"}:
            break
        time.sleep(0.02)
        job = client.get(f"/api/jobs/{job_id}").json()
    assert job["state"] == "completed"
    assert job["downloaded"] == 1
    saved = client.get("/api/manifest").json()
    assert saved["artifacts"][0]["id"] == "a-1"
    assert saved["artifacts"][0]["type"] == "report"


def test_server_requires_confirmation_for_heavy_artifacts(tmp_path):
    source = FakeAdapter()
    audio = Artifact("audio-1", source.notebook.id, "audio", "Audio", None, "v1",
                     [ArtifactFile("audio.m4a", "audio/mp4", 10, "sha")])
    source.list_artifacts = lambda notebook_id, artifact_type=None: [audio]
    client = TestClient(create_app(source, tmp_path))
    response = client.post("/api/artifacts/download", json={"notebook_id": source.notebook.id,
                                                              "artifact_ids": ["audio-1"]})
    assert response.status_code == 400
    assert "confirm_heavy" in response.json()["detail"]
