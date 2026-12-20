import inspect

import pytest


def test_notebooklm_py_contract_matches_adapter_calls():
    notebooklm = pytest.importorskip("notebooklm")
    from notebooklm import NotebookLMClient
    from notebooklm._artifacts import ArtifactsAPI
    from notebooklm._notebooks import NotebooksAPI
    from notebooklm._web.artifacts import WebArtifactsAPI

    storage_params = inspect.signature(NotebookLMClient.from_storage).parameters
    assert "path" in storage_params
    assert "profile" in storage_params
    assert "storage_path" not in storage_params
    assert set(inspect.signature(NotebooksAPI.list).parameters) == {"self"}
    assert "notebook_id" in inspect.signature(ArtifactsAPI.list).parameters
    assert "notebook_id" in inspect.signature(ArtifactsAPI.list_with_status).parameters
    assert callable(getattr(WebArtifactsAPI, "_list_raw", None))
    assert callable(getattr(WebArtifactsAPI, "_list_mind_maps", None))
    assert "artifact_id" in inspect.signature(ArtifactsAPI.get).parameters
    for method_name in (
        "download_audio", "download_video", "download_slide_deck", "download_infographic",
        "download_mind_map", "download_quiz", "download_flashcards", "download_data_table",
        "download_report",
    ):
        method = getattr(ArtifactsAPI, method_name, None)
        assert method is not None
        parameters = inspect.signature(method).parameters
        assert "notebook_id" in parameters
        assert "output_path" in parameters
        assert "artifact_id" in parameters
