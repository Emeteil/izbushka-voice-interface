import json
import os
from pathlib import Path
import sys


def prepare(config):
    from huggingface_hub import snapshot_download
    from piper.download_voices import download_voice
    from piper.voice import PiperVoice

    root = Path(config["cache_dir"])
    root.mkdir(parents=True, exist_ok=True)
    from manual_assets import import_qwen, manual_whisper
    import_qwen(root, config.get("model"))
    ollama = None
    if config.get("managed_ollama"):
        from model_assets import install_ollama
        ollama = install_ollama(root)
    whisper = config.get("whisper_model", "small")
    if whisper == "small":
        whisper = manual_whisper(root, whisper) or whisper
    if not Path(whisper).is_dir():
        repo = whisper if "/" in whisper else "Systran/faster-whisper-" + whisper
        whisper = snapshot_download(repo, cache_dir=str(root / "huggingface"),
                                    revision=config.get("whisper_revision", "main"))
    voice = config.get("piper_voice", "ru_RU-irina-medium")
    voices = root / "piper"
    voices.mkdir(exist_ok=True)
    model = voices / (voice + ".onnx")
    ready = voices / (voice + ".ready")
    valid = False
    if model.exists() and model.with_suffix(".onnx.json").exists():
        try:
            PiperVoice.load(model)
            valid = True
        except Exception:
            ready.unlink(missing_ok=True)
    if not valid:
        download_voice(voice, voices, force_redownload=True)
        PiperVoice.load(model)
    temporary = ready.with_suffix(".tmp")
    temporary.write_text("ready")
    os.replace(temporary, ready)
    result = root / "prepared.json"
    temporary = result.with_suffix(".tmp")
    temporary.write_text(json.dumps({"whisper": whisper, "piper": str(voices), "ollama": ollama}))
    os.replace(temporary, result)


if __name__ == "__main__":
    prepare(json.loads(sys.stdin.read()))
