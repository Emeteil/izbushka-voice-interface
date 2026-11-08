import json
import os
from pathlib import Path
from urllib.request import Request, urlopen


def configure_piper(voice):
    path = Path(voice.espeak_data_dir)
    if os.name == "nt" and not str(path).isascii():
        import ctypes
        buffer = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
        if not size or size >= len(buffer) or not buffer.value.isascii():
            raise RuntimeError("piper_requires_ascii_espeak_path")
        path = Path(buffer.value)
    if not (path / "phontab").is_file():
        raise RuntimeError("piper_espeak_data_missing")
    voice.espeak_data_dir = path


def warm_model(base_url, model, keep_alive="30m"):
    url = base_url.rstrip("/").removesuffix("/v1") + "/api/chat"
    payload = {"model": model, "messages": [{"role": "user", "content": "Hi"}],
               "stream": False, "think": False, "keep_alive": keep_alive,
               "options": {"num_predict": 1, "num_ctx": 4096}}
    request = Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=180) as response:
        result = json.load(response)
    if result.get("error") or not result.get("done") or not result.get("eval_count", 0):
        raise RuntimeError("ollama_warmup_failed")
