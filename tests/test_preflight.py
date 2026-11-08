import json
from types import SimpleNamespace

import pytest

from voice_runtime import preflight


def test_piper_data_must_exist(tmp_path):
    voice = SimpleNamespace(espeak_data_dir=tmp_path)
    with pytest.raises(RuntimeError, match="piper_espeak_data_missing"):
        preflight.configure_piper(voice)
    (tmp_path / "phontab").write_bytes(b"data")
    preflight.configure_piper(voice)
    assert (voice.espeak_data_dir / "phontab").is_file()


@pytest.mark.parametrize("result,valid", [
    ({"done": True, "eval_count": 1}, True),
    ({"done": True}, False),
    ({"error": "load failed"}, False),
])
def test_warmup_requires_real_generation(monkeypatch, result, valid):
    requests = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return json.dumps(result).encode()

    def open_request(request, timeout):
        requests.append(request)
        assert timeout == 180
        return Response()

    monkeypatch.setattr(preflight, "urlopen", open_request)
    if valid:
        preflight.warm_model("http://127.0.0.1:11435/v1", "test-model")
    else:
        with pytest.raises(RuntimeError, match="ollama_warmup_failed"):
            preflight.warm_model("http://127.0.0.1:11435/v1", "test-model")
    payload = json.loads(requests[0].data)
    assert payload["options"]["num_predict"] == 1
    assert payload["keep_alive"] == "30m"
    assert requests[0].full_url == "http://127.0.0.1:11435/api/chat"
