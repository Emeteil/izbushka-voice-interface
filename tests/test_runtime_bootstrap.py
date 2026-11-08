from pathlib import Path

import pytest

import runtime_bootstrap


def test_install_failure_never_marks_runtime_complete(tmp_path, monkeypatch):
    (tmp_path / "requirements.runtime.lock").write_text("pipecat-ai==1.15.0")
    (tmp_path / "runtime_check.py").write_text("")
    monkeypatch.setenv("IZB_VOICE_RUNTIME_DIR", str(tmp_path / "cache"))

    def fail(*args, **kwargs):
        raise runtime_bootstrap.subprocess.CalledProcessError(1, "uv")

    monkeypatch.setattr(runtime_bootstrap.subprocess, "run", fail)
    with pytest.raises(runtime_bootstrap.subprocess.CalledProcessError):
        runtime_bootstrap.prepare(tmp_path)
    assert not list((tmp_path / "cache").rglob(".complete"))


def test_successful_runtime_is_reused(tmp_path, monkeypatch):
    (tmp_path / "requirements.runtime.lock").write_text("pipecat-ai==1.15.0")
    (tmp_path / "runtime_check.py").write_text("")
    monkeypatch.setenv("IZB_VOICE_RUNTIME_DIR", str(tmp_path / "cache"))
    calls = []

    def install(cmd, **kwargs):
        calls.append(cmd)
        if "venv" in cmd:
            root = Path(cmd[-1])
            python = root / ("Scripts/python.exe" if runtime_bootstrap.os.name == "nt" else "bin/python")
            python.parent.mkdir(parents=True)
            python.touch()

    monkeypatch.setattr(runtime_bootstrap.subprocess, "run", install)
    first = runtime_bootstrap.prepare(tmp_path)
    count = len(calls)
    assert runtime_bootstrap.prepare(tmp_path) == first
    assert len(calls) == count + 1
