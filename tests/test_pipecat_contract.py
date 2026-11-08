import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from voice_runtime.connector import VoiceConnector
from voice_runtime.pipecat import PipecatAdapter, normalize_schema

pytest.importorskip("pipecat")


def test_tool_schema_normalizes_nested_types():
    assert normalize_schema({"type": "OBJECT", "properties": {"n": {"type": "INTEGER"}}}) == {
        "type": "object", "properties": {"n": {"type": "integer"}}}


def test_camera_tool_preserves_function_call_identity():
    async def run():
        connector = VoiceConnector({})
        adapter = PipecatAdapter(connector)
        frames = []

        async def capture():
            return b"pixels"

        async def queue(frame):
            frames.append(frame)

        async def result(value):
            raise AssertionError("Image result must be completed by the context aggregator")

        adapter._read_camera_frame = capture
        adapter.task = SimpleNamespace(queue_frame=queue)
        await adapter._look_at_camera(SimpleNamespace(
            function_name="look_at_camera", tool_call_id="call-1", result_callback=result))
        assert frames[0].request.tool_call_id == "call-1"
        assert frames[0].request.result_callback is result
        assert frames[0].append_to_context
    asyncio.run(run())


@pytest.mark.parametrize("failure", [None, "bad_image", "stream", "http_error"])
def test_camera_reads_single_jpeg_and_closes_response(monkeypatch, failure):
    import cv2
    import numpy as np
    import requests

    image = np.zeros((12, 16, 3), dtype=np.uint8)
    image[:, :] = [10, 70, 200]
    encoded, jpeg = cv2.imencode(".jpg", image)
    assert encoded
    closed = []

    class Response:
        headers = {"Content-Type": "multipart/x-mixed-replace" if failure == "stream" else "image/jpeg"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            closed.append(True)

        def raise_for_status(self):
            if failure == "http_error":
                raise requests.HTTPError("503")

        def iter_content(self, chunk_size):
            assert chunk_size == 65536
            yield b"invalid" if failure == "bad_image" else jpeg.tobytes()

    def get(url, **kwargs):
        assert url == "http://127.0.0.1:8000/api/webcam/snapshot"
        assert kwargs["timeout"] == (2, 3)
        assert kwargs["stream"] is True
        assert kwargs["params"] == {"token": "test-only"}
        return Response()

    monkeypatch.setenv("MASTER_TOKEN", "test-only")
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setitem(sys.modules, "settings", SimpleNamespace(settings={"web_core": {"port": 8000}}))
    adapter = PipecatAdapter(VoiceConnector({}))
    if failure:
        with pytest.raises((ValueError, requests.HTTPError)):
            asyncio.run(adapter._read_camera_frame())
    else:
        pixels = asyncio.run(adapter._read_camera_frame())
        assert len(pixels) == 640 * 480 * 3
        assert pixels[0] > pixels[1] > pixels[2]
    assert closed == [True]


def test_camera_failure_completes_tool_with_error():
    async def run():
        events = []
        results = []
        adapter = PipecatAdapter(VoiceConnector({}, emit=lambda event, data: events.append((event, data))))

        async def fail():
            raise TimeoutError()

        async def result(value):
            results.append(value)

        adapter._read_camera_frame = fail
        await adapter._look_at_camera(SimpleNamespace(result_callback=result))
        assert results == [{"status": "error", "message": "camera_frame_unavailable"}]
        assert events[-1][0] == "voice.tool_result"
        assert events[-1][1]["result"] == results[0]
    asyncio.run(run())


def test_realtime_rejects_hang_up_execution():
    async def run():
        connector = VoiceConnector({"mode": "realtime"})
        with pytest.raises(ValueError, match="tool_unavailable"):
            await connector.execute_tool("hang_up", {})
    asyncio.run(run())


@pytest.mark.parametrize("kind", ["gemini_live", "openai_realtime", "local"])
def test_real_pipeline_lifecycle_without_network_or_audio(monkeypatch, tmp_path, kind):
    from pipecat.processors.frame_processor import FrameProcessor
    from pipecat.services.google.gemini_live import llm as google
    from pipecat.services.openai.realtime import llm as openai
    from pipecat.services.openai import llm as text_llm
    from voice_runtime import speech
    from pipecat.services.piper import tts as piper
    from voice_runtime import audio
    from voice_runtime import preflight

    class PassThrough(FrameProcessor):
        Settings = SimpleNamespace

        def __init__(self, *args, **kwargs):
            super().__init__()

        def register_function(self, name, *args, **kwargs):
            assert name != "hang_up"

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)

        async def close_device(self):
            pass

    monkeypatch.setattr(google, "GeminiLiveLLMService", PassThrough)
    monkeypatch.setattr(openai, "OpenAIRealtimeLLMService", PassThrough)
    monkeypatch.setattr(audio, "SoundInput", PassThrough)
    monkeypatch.setattr(audio, "SoundOutput", PassThrough)
    monkeypatch.setattr(text_llm, "OpenAILLMService", PassThrough)
    monkeypatch.setattr(speech, "CachedWhisperSTTService", PassThrough)
    monkeypatch.setattr(piper, "PiperTTSService", PassThrough)
    monkeypatch.setattr(preflight, "configure_piper", lambda voice: None)
    PassThrough._voice = None
    monkeypatch.setitem(sys.modules, "settings", SimpleNamespace(storage_folder=str(tmp_path)))

    class Prepared:
        returncode = 0

        async def communicate(self, data):
            config = json.loads(data)
            cache = Path(config["cache_dir"])
            cache.mkdir(parents=True, exist_ok=True)
            (cache / "prepared.json").write_text(json.dumps({"whisper": "cached", "piper": str(cache)}))

    async def spawn(*args, **kwargs):
        return Prepared()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def run():
        config = {"engine": "pipecat", "profile": "test", "camera_enabled": False,
                  "models_dir": str(tmp_path / "shared-models"),
                  "profiles": {"test": {"kind": kind, "model": "test", "api_key_env": None,
                                        "base_url": "http://127.0.0.1/v1"}}}
        connector = VoiceConnector(config)
        connector.external_tools.append(SimpleNamespace(name="hang_up"))
        adapter = PipecatAdapter(connector)

        def emit(event, state):
            if event == "voice.state" and state["status"] == "active":
                asyncio.create_task(adapter.task.cancel())

        connector.emit = emit
        try:
            await asyncio.wait_for(adapter._pipeline(), timeout=10)
            assert connector.status == "active"
            if kind == "local":
                assert (tmp_path / "shared-models" / "prepared.json").exists()
        finally:
            await adapter.close()
    asyncio.run(run())
