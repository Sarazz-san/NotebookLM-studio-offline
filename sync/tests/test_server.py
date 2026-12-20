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
    assert response.json()[0]["counts"] == {"report": 1}
    response = client.get(f"/api/notebooks/{source.notebook.id}/artifacts")
    assert response.json()[0]["state"] == "remote"
    assert client.get("/api/manifest").json()["artifacts"] == []


def test_server_rejects_library_path_traversal(tmp_path):
    client = TestClient(create_app(FakeAdapter(), tmp_path))
    assert client.get("/library/../manifest.json").status_code == 404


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
