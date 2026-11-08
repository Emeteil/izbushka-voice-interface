import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

import manual_assets


def test_manual_whisper_requires_complete_local_model(tmp_path):
    folder = tmp_path / "whisper-small"
    folder.mkdir()
    with pytest.raises(ValueError, match="files_missing"):
        manual_assets.manual_whisper(tmp_path, "small")
    for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
        (folder / name).write_text("test")
    assert manual_assets.manual_whisper(tmp_path, "small") == str(folder.resolve())


def test_manual_qwen_import_verifies_and_reuses_local_files(tmp_path, monkeypatch):
    model, projector, config = b"model", b"projector", b"config"
    model_hash = hashlib.sha256(model).hexdigest()
    projector_hash = hashlib.sha256(projector).hexdigest()
    config_hash = hashlib.sha256(config).hexdigest()
    monkeypatch.setattr(manual_assets, "MODEL_HASH", model_hash)
    monkeypatch.setattr(manual_assets, "PROJECTOR_HASH", projector_hash)
    manifest = {"config": {"digest": "sha256:" + config_hash, "size": len(config)}, "layers": [{}, {}]}
    monkeypatch.setattr(manual_assets, "MANIFEST", manifest)
    folder = tmp_path / "qwen3.5-2b-q4_K_M"
    folder.mkdir()
    (folder / "model.gguf").write_bytes(model)
    (folder / "mmproj.gguf").write_bytes(projector)
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            return config

    def retrieve(*args, **kwargs):
        calls.append(True)
        return Response()

    monkeypatch.setattr(manual_assets, "urlopen", retrieve)
    assert manual_assets.import_qwen(tmp_path, manual_assets.MODEL_TAG)
    assert not (folder / "model.gguf").exists()
    assert manual_assets.import_qwen(tmp_path, manual_assets.MODEL_TAG)
    assert len(calls) == 1
    saved = tmp_path / "ollama-models/manifests/registry.ollama.ai/library/qwen3.5/2b-q4_K_M"
    assert json.loads(saved.read_text()) == manifest


def test_manual_qwen_invalid_weights_never_publish_manifest(tmp_path):
    folder = tmp_path / "qwen3.5-2b-q4_K_M"
    folder.mkdir()
    (folder / "model.gguf").write_text("invalid")
    (folder / "mmproj.gguf").write_text("invalid")
    with pytest.raises(ValueError, match="checksum_mismatch"):
        manual_assets.import_qwen(tmp_path, manual_assets.MODEL_TAG)
    assert not (tmp_path / "ollama-models/manifests").exists()


def test_manual_piper_files_are_validated_without_redownload(tmp_path, monkeypatch):
    from prepare_models import prepare

    whisper = tmp_path / "whisper-small"
    whisper.mkdir()
    for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
        (whisper / name).write_text("test")
    voices = tmp_path / "piper"
    voices.mkdir()
    (voices / "ru_RU-irina-medium.onnx").write_text("test")
    (voices / "ru_RU-irina-medium.onnx.json").write_text("{}")

    def unexpected(*args, **kwargs):
        raise AssertionError("Manual files must not be downloaded again")

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=unexpected))
    monkeypatch.setitem(sys.modules, "piper.download_voices", SimpleNamespace(download_voice=unexpected))
    monkeypatch.setitem(sys.modules, "piper.voice",
                        SimpleNamespace(PiperVoice=SimpleNamespace(load=lambda p: object())))
    prepare({"cache_dir": str(tmp_path), "whisper_model": "small"})
    assert (voices / "ru_RU-irina-medium.ready").exists()
    assert json.loads((tmp_path / "prepared.json").read_text())["whisper"] == str(whisper.resolve())
