import pytest

import runtime_check


def test_wrong_python_is_rejected_before_importing_engines(monkeypatch):
    imported = []
    monkeypatch.setattr(runtime_check.sys, "version_info", (3, 10))
    monkeypatch.setattr(runtime_check, "import_module", imported.append)
    with pytest.raises(RuntimeError, match="Python 3.12"):
        runtime_check.check()
    assert imported == []


def test_python312_checks_both_engines(monkeypatch):
    imported = []
    monkeypatch.setattr(runtime_check.sys, "version_info", (3, 12))
    monkeypatch.setattr(runtime_check, "import_module", imported.append)
    runtime_check.check()
    assert "pipecat.pipeline.worker" in imported
    assert "gemini_engine" in imported
    assert "openwakeword" in imported
