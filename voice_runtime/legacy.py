from .media import LegacyAudio, LegacyCamera, distributed
import asyncio
import os
import threading


class LegacyAdapter:
    def __init__(self, connector):
        self.connector = connector
        self.client = None
        self.detector = None
        self.thread = None
        self.session = None
        self.loop = None
        self.audio_in = None
        self.audio_out = None
        self.camera = None
        self.session_tasks = set()

    async def run(self):
        from wake_word_runtime import RuntimeWakeWordDetector
        from settings import settings

        self.loop = asyncio.get_running_loop()
        self.lock = threading.RLock()
        cfg = settings.get("wake_word_settings", {})
        self.detector = RuntimeWakeWordDetector(
            wakeword_models=cfg.get("model_name"), threshold=cfg.get("threshold", 0.4),
            cooldown_sec=cfg.get("cooldown_sec", 3), init_delay_sec=cfg.get("init_delay_sec", 3),
            audio_lock=self.lock, enabled=True)
        self.detector.callback = lambda word: self.trigger()
        self.thread = threading.Thread(target=self.detector.start, daemon=True)
        self.thread.start()
        self.connector.ready()
        while self.thread.is_alive():
            if self.session and self.session.done():
                self.session.result()
                self.session = None
            await asyncio.sleep(0.5)
        raise RuntimeError("wake_word_stopped")

    def trigger(self):
        if self.loop:
            self.loop.call_soon_threadsafe(self._start_session)

    def _start_session(self):
        if self.session is None or self.session.done():
            self.session = asyncio.create_task(self._session())

    async def _session(self):
        from gemini_engine.gemini_client import GeminiClient
        from gemini_engine.handlers import DefaultMicHandler, DefaultSpeakerHandler
        from gemini_engine.tools.system import HangUp
        from custom_handlers import LoopbackCameraHandler
        from settings import settings

        self.detector.pause()
        finished = asyncio.Event()
        failed = []
        self.connector.status = "starting"
        self.connector.publish()
        try:
            if distributed():
                self.audio_in = self.audio_out = LegacyAudio()
                self.camera = LegacyCamera()
            else:
                self.audio_in = DefaultMicHandler(audio_lock=self.lock)
                self.audio_out = DefaultSpeakerHandler(audio_lock=self.lock)
                self.audio_out.start()
                url = "http://127.0.0.1:80/api/webcam/snapshot?token=" + os.environ.get("MASTER_TOKEN", "")
                self.camera = LoopbackCameraHandler(url=url)
            self.audio_in.start()
            prompt = self.connector.system_prompt
            if self.connector.memory:
                prompt += "\n" + self.connector.memory.get_context_string()
            self.client = GeminiClient(
                api_key=os.environ.get("GEMINI_API_KEY", ""), system_prompt=prompt,
                model_name=self.connector.config.get("legacy_model", "gemini-2.5-flash-native-audio-preview-12-2025"),
                proxy=os.environ.get("GEMINI_PROXY"), media_handler=self.camera, memory=self.connector.memory,
                enable_ducking=settings.get("assistant_settings", {}).get("enable_ducking", True),
                silence_timeout=settings.get("assistant_settings", {}).get("silence_timeout", 60))
            self.client.verbose = False
            self.client.loop = self.loop
            self.client.audio_in = self.audio_in
            self.client.audio_out = self.audio_out
            self.client.on_disconnect = finished.set
            self.client.on_error = lambda error: (failed.append(True), finished.set())
            self.client.on_message = lambda text: self.connector.emit(
                "voice.message", {"role": "assistant", "text": text})
            self.client.on_tool_call = lambda name, args: self.connector.emit(
                "voice.tool_call", {"name": name, "args": args})
            self.client.on_tool_result = lambda name, result: self.connector.emit(
                "voice.tool_result", {"name": name, "result": result})

            def ready():
                self.connector.status = "active"
                self.connector.publish()

            self.client.on_ready = ready
            for tool in self.connector.external_tools:
                self.client.register_tool(tool)

            def hang_up(summary=None):
                if summary and self.connector.memory:
                    self.connector.memory.add_summary(summary)
                finished.set()

            self.client.register_tool(HangUp(on_hangup_callback=hang_up))
            await asyncio.wait_for(self.client.connect(), timeout=30)
            self.session_tasks = {
                task for task in asyncio.all_tasks()
                if getattr(task.get_coro(), "cr_frame", None)
                and task.get_coro().cr_frame.f_locals.get("self") is self.client
            }
            await finished.wait()
            if failed:
                raise RuntimeError("legacy_provider_failed")
        finally:
            await self._close_session()
            if self.connector.enabled:
                self.detector.unpause()
                self.connector.ready()

    async def _close_session(self):
        if self.client:
            await self.client.disconnect()
        for task in self.session_tasks:
            task.cancel()
        await asyncio.gather(*self.session_tasks, return_exceptions=True)
        self.session_tasks.clear()
        for audio in (self.audio_in, self.audio_out):
            if audio:
                audio.stop()
        if self.camera:
            self.camera.close()
        self.client = self.audio_in = self.audio_out = self.camera = None

    async def close(self):
        if self.detector:
            self.detector.stop()
        if self.session:
            self.session.cancel()
            await asyncio.gather(self.session, return_exceptions=True)
        await self._close_session()
        if self.thread:
            await asyncio.to_thread(self.thread.join, 5)
            if self.thread.is_alive():
                raise RuntimeError("wake_word_cleanup_failed")
