import asyncio
import sys
import threading
from types import SimpleNamespace

import pytest

from voice_runtime.connector import VoiceConnector
from voice_runtime.legacy import LegacyAdapter


def test_legacy_failure_before_ready_releases_audio_and_camera(monkeypatch):
    resources = []

    class Audio:
        def __init__(self, **kwargs):
            self.stopped = False
            resources.append(self)

        def start(self):
            pass

        def stop(self):
            self.stopped = True

    class Camera(Audio):
        def close(self):
            self.stopped = True

    class Client:
        def __init__(self, **kwargs):
            pass

        def register_tool(self, tool):
            pass

        async def connect(self):
            self.on_error(RuntimeError("no connection"))

        async def disconnect(self):
            pass

    monkeypatch.setitem(sys.modules, "gemini_engine.gemini_client", SimpleNamespace(GeminiClient=Client))
    monkeypatch.setitem(sys.modules, "gemini_engine.handlers", SimpleNamespace(
        DefaultMicHandler=Audio, DefaultSpeakerHandler=Audio))
    monkeypatch.setitem(sys.modules, "gemini_engine.tools.system", SimpleNamespace(HangUp=lambda **kw: None))
    monkeypatch.setitem(sys.modules, "custom_handlers", SimpleNamespace(LoopbackCameraHandler=Camera))
    monkeypatch.setitem(sys.modules, "settings", SimpleNamespace(settings={}))

    async def run():
        connector = VoiceConnector({"engine": "gemini_engine"})
        adapter = LegacyAdapter(connector)
        adapter.lock = threading.RLock()
        adapter.detector = SimpleNamespace(pause=lambda: None, unpause=lambda: None)
        adapter.loop = asyncio.get_running_loop()
        with pytest.raises(RuntimeError, match="legacy_provider_failed"):
            await adapter._session()
        assert len(resources) == 3
        assert all(resource.stopped for resource in resources)
        assert not adapter.session_tasks
    asyncio.run(run())
