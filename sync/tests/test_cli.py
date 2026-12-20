import subprocess
import tomllib
from pathlib import Path
import pytest

import studio_sync.cli as cli
from studio_sync.adapter.notebooklm_py import NotebookLMPyAdapter


def test_browser_extra_declares_notebooklm_browser():
    config = tomllib.loads(Path(__file__).parents[1].joinpath("pyproject.toml").read_text())
    assert "notebooklm-py[browser]" in config["project"]["optional-dependencies"]["browser"]


def test_login_rejects_unsupported_browser(monkeypatch):
    monkeypatch.setenv("STUDIO_SYNC_LOGIN_BROWSER", "firefox")
    with pytest.raises(RuntimeError) as error:
        NotebookLMPyAdapter(Path("session")).login()
    assert "firefox" in str(error.value)
    assert "msedge" in str(error.value)


def test_login_error_is_clear_and_non_traceback(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0])
    monkeypatch.setattr("studio_sync.adapter.notebooklm_py.subprocess.run", fail)
    with pytest.raises(RuntimeError) as error:
        NotebookLMPyAdapter(Path("session")).login()
    assert "extra navigateur" in str(error.value)
    assert "[browser]" in str(error.value)


def test_cli_resolves_relative_session_from_project_root(monkeypatch):
    captured = {}
    class FakeSource:
        def __init__(self, session):
            captured["session"] = session
        def login(self):
            pass
    monkeypatch.setattr(cli, "NotebookLMPyAdapter", FakeSource)
    monkeypatch.setenv("STUDIO_SYNC_SESSION", "auth-session")
    assert cli.main(["login"]) == 0
    assert captured["session"] == Path(cli.__file__).resolve().parents[2] / "auth-session"


def test_cli_prints_login_error_without_traceback(monkeypatch, capsys):
    class FailingSource:
        def __init__(self, session):
            pass
        def login(self):
            raise RuntimeError("Cause probable : playwright install chromium")
    monkeypatch.setattr(cli, "NotebookLMPyAdapter", FailingSource)
    assert cli.main(["login"]) == 1
    output = capsys.readouterr().out
    assert output.startswith("Erreur :")
    assert "playwright install chromium" in output
