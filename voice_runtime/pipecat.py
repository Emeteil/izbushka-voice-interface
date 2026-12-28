import asyncio
from .media import FrameProvider, distributed
import os
import json
import sys
from pathlib import Path


def normalize_schema(value):
    if isinstance(value, dict):
        return {k: v.lower() if k == "type" and isinstance(v, str) else normalize_schema(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [normalize_schema(v) for v in value]
    return value


class PipecatAdapter:
    def __init__(self, connector):
        self.connector = connector
        self.task = None
        self.audio_in = None
        self.audio_out = None
        self.camera = None
        self.frames = FrameProvider()
        self.detector = None
        self.detector_thread = None
        self.triggered = asyncio.Event()
        self.preparer = None
        self.ollama = None
        self.llm_client = None

    def trigger(self):
        self.connector.emit("voice.turn", {"kind": "wake"})
        self.loop.call_soon_threadsafe(self.triggered.set)

    async def run(self):
        self.loop = asyncio.get_running_loop()
        if self.connector.mode == "wake_word":
            import threading
            from settings import settings
            from wake_word_runtime import RuntimeWakeWordDetector
            cfg = settings.get("wake_word_settings", {})
            self.detector = RuntimeWakeWordDetector(
                wakeword_models=cfg.get("model_name"), threshold=cfg.get("threshold", 0.4),
                cooldown_sec=cfg.get("cooldown_sec", 3), init_delay_sec=cfg.get("init_delay_sec", 3),
                audio_lock=threading.RLock(), enabled=True)
            self.detector.callback = lambda word: self.trigger()
            self.detector_thread = threading.Thread(target=self.detector.start, daemon=True)
            self.detector_thread.start()
            self.connector.ready()
            while True:
                await self.triggered.wait()
                self.triggered.clear()
                self.detector.pause()
                try:
                    await self._pipeline()
                finally:
                    await self._close_pipeline()
                self.detector.unpause()
                self.connector.ready()
        else:
            await self._pipeline()

    async def _pipeline(self):
        from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
        from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.pipeline.pipeline import Pipeline
        from pipecat.workers.runner import WorkerRunner
        from pipecat.pipeline.worker import PipelineWorker, PipelineParams
        from pipecat.processors.aggregators.llm_context import LLMContext
        from pipecat.processors.aggregators.llm_response_universal import (
            LLMContextAggregatorPair, LLMUserAggregatorParams)
        from pipecat.transports.base_transport import TransportParams
        from pipecat.turns.user_mute.always_user_mute_strategy import AlwaysUserMuteStrategy
        from .audio import SoundInput, SoundOutput

        cfg = self.connector.config["profiles"][self.connector.profile]
        prompt = self.connector.system_prompt
        if self.connector.memory:
            prompt += "\n" + self.connector.memory.get_context_string()
        if self.connector.mode == "realtime":
            prompt += "\nПосле прощания дождись нового обращения. Голосом управляет оператор."
        key = os.environ.get(cfg.get("api_key_env") or "", "")
        kind = cfg["kind"]
        stt = tts = None
        if kind == "gemini_live":
            from pipecat.services.google.gemini_live.llm import GeminiLiveLLMService
            llm = GeminiLiveLLMService(
                api_key=key, inference_on_context_initialization=False,
                settings=GeminiLiveLLMService.Settings(
                    model=cfg["model"], system_instruction=prompt, voice=cfg.get("voice", "Charon")))
        elif kind == "openai_realtime":
            from .network import profile_proxy
            from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService
            service = OpenAIRealtimeLLMService
            options = {}
            proxy = profile_proxy(cfg)
            if proxy:
                from .openrouter import ProxyOpenAIRealtimeLLMService
                service = ProxyOpenAIRealtimeLLMService
                options["proxy"] = proxy
            llm = service(api_key=key, **options, settings=service.Settings(
                model=cfg["model"], system_instruction=prompt))
        else:
            from pipecat.services.openai.llm import OpenAILLMService
            from .speech import CachedWhisperSTTService
            from pipecat.services.piper.tts import PiperTTSService
            from pipecat.transcriptions.language import Language
            from settings import storage_folder
            cache = Path(self.connector.config.get("models_dir") or Path(storage_folder) / "models").resolve()
            self.connector.status = "preparing"
            self.connector.publish()
            self.preparer = await asyncio.create_subprocess_exec(
                sys.executable, str(Path(__file__).resolve().parent.parent / "prepare_models.py"),
                stdin=asyncio.subprocess.PIPE)
            try:
                await asyncio.wait_for(self.preparer.communicate(json.dumps(
                    {**cfg, "cache_dir": str(cache)}).encode()), timeout=1200)
                if self.preparer.returncode:
                    raise RuntimeError("local_model_preparation_failed")
            finally:
                if self.preparer.returncode is None:
                    self.preparer.terminate()
                    await self.preparer.wait()
            prepared = json.loads((cache / "prepared.json").read_text())
            if cfg.get("managed_ollama"):
                from .ollama import ManagedOllama
                self.ollama = ManagedOllama()
                await self.ollama.start(prepared["ollama"], str(cache / "ollama-models"), cfg["model"])
            extra = {"reasoning_effort": cfg.get("reasoning_effort", "none")} if (
                cfg.get("managed_ollama") or cfg.get("reasoning_effort")) else {}
            from .network import profile_proxy
            proxy = profile_proxy(cfg)
            service = OpenAILLMService
            options = {}
            if proxy:
                from .openrouter import ProxyOpenAILLMService
                service = ProxyOpenAILLMService
                options["proxy"] = proxy
            extra.update(cfg.get("extra", {}))
            llm = service(api_key=key or "local", base_url=cfg["base_url"], **options,
                          settings=OpenAILLMService.Settings(
                              model=cfg["model"], max_tokens=cfg.get("max_tokens", 256), extra=extra))
            self.llm_client = getattr(llm, "_client", None)
            stt = CachedWhisperSTTService(device="cpu", compute_type="int8", settings=CachedWhisperSTTService.Settings(
                model=prepared["whisper"], language=Language.RU))
            voice_dir = Path(prepared["piper"])
            voice_dir.mkdir(parents=True, exist_ok=True)
            tts = PiperTTSService(download_dir=voice_dir, settings=PiperTTSService.Settings(
                voice=cfg.get("piper_voice", "ru_RU-irina-medium")))
            from .preflight import configure_piper, warm_model
            configure_piper(tts._voice)
            if cfg.get("managed_ollama") or cfg.get("preload_model", False):
                await asyncio.to_thread(warm_model, cfg["base_url"], cfg["model"])
        tools = []
        for tool in self.connector.external_tools:
            if self.connector.mode == "realtime" and tool.name == "hang_up":
                continue
            schema = normalize_schema(tool.parameters)
            tools.append(FunctionSchema(name=tool.name, description=tool.description,
                                        properties=schema.get("properties", {}), required=schema.get("required", [])))

            async def invoke(params):
                try:
                    result = await self.connector.execute_tool(params.function_name, params.arguments)
                except Exception:
                    result = {"status": "error", "message": "tool_execution_failed"}
                await params.result_callback(result)

            llm.register_function(tool.name, invoke)
        if kind == "local" and cfg.get("vision", False) and self.connector.config.get("camera_enabled", True):
            tools.append(FunctionSchema(
                name="look_at_camera", description=(
                    "КАМЕРА — ТВОИ ГЛАЗА. Получить свежий кадр перед ответом собеседнику. "
                    "ОБЯЗАТЕЛЬНО вызывай, если спрашивают, что ты видишь, или показывают предмет. "
                    "Дождись изображения и ответь по нему. Не повторяй вызов для того же вопроса."),
                properties={}, required=[]))
            llm.register_function("look_at_camera", self._look_at_camera)
        context = LLMContext(messages=[{"role": "system", "content": prompt}], tools=ToolsSchema(standard_tools=tools))
        pair = LLMContextAggregatorPair(context, user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(), user_mute_strategies=[AlwaysUserMuteStrategy()]
            if self.connector.config.get("mute_while_speaking", True) else []))

        @pair.user().event_handler("on_user_turn_started")
        async def started(aggregator, *args):
            self.connector.emit("voice.turn", {"kind": "user_started"})

        @pair.user().event_handler("on_user_turn_stopped")
        async def stopped(aggregator, *args):
            self.connector.emit("voice.turn", {"kind": "user_stopped"})

        @pair.user().event_handler("on_user_turn_message_added")
        async def user_message(aggregator, message):
            if message.content:
                self.connector.message("user", message.content)

        @pair.assistant().event_handler("on_assistant_turn_stopped")
        async def assistant_message(aggregator, message):
            self.connector.message("assistant", message.content, interrupted=message.interrupted)
            if kind == "local" and not aggregator.has_function_calls_in_progress:
                from .context_window import dialogue_window
                context.set_messages(dialogue_window(context.get_messages(), cfg.get("max_user_turns", 12)))

        params = TransportParams(audio_in_enabled=True, audio_out_enabled=True,
                                 audio_in_sample_rate=16000, audio_out_sample_rate=24000)
        self.audio_in = SoundInput(params, self.connector.config.get("input_device"))
        self.audio_out = SoundOutput(params, self.connector.config.get("output_device"))
        stages = [self.audio_in]
        if stt:
            stages.append(stt)
        stages.extend([pair.user(), llm])
        if tts:
            stages.append(tts)
        stages.extend([self.audio_out, pair.assistant()])
        self.task = PipelineWorker(Pipeline(stages), params=PipelineParams(
            audio_in_sample_rate=16000, audio_out_sample_rate=24000),
            enable_rtvi=False, idle_timeout_secs=self.connector.config.get("idle_timeout_s", 60)
            if self.connector.mode == "wake_word" else None)

        @self.task.event_handler("on_pipeline_error")
        async def pipeline_error(task, frame):
            self.connector.error = "voice_pipeline_failed"
            self.connector.status = "error"
            self.connector.publish()
            await task.cancel()

        @self.task.event_handler("on_pipeline_timeout")
        async def pipeline_timeout(task, frame):
            await pipeline_error(task, frame)

        @self.task.event_handler("on_pipeline_started")
        async def pipeline_started(task, frame):
            self.connector.status = "active"
            self.connector.publish()

        camera_task = None
        if kind != "local" and self.connector.config.get("camera_enabled", True):
            camera_task = asyncio.create_task(self._video())
        try:
            runner = WorkerRunner(handle_sigint=False)
            await runner.add_workers(self.task)
            await runner.run()
            if self.connector.error:
                raise RuntimeError("voice_pipeline_failed")
        finally:
            if camera_task:
                camera_task.cancel()
                await asyncio.gather(camera_task, return_exceptions=True)

    async def _video(self):
        from pipecat.frames.frames import InputImageRawFrame
        while True:
            await asyncio.sleep(1)
            try:
                frame = await self._read_camera_frame(fresh=False)
                await self.task.queue_frame(InputImageRawFrame(image=frame, size=(640, 480), format="RGB"))
            except Exception:
                self.connector.emit("voice.error", {"message": "camera_frame_unavailable"})

    async def _read_camera_frame(self, fresh=True):
        import cv2
        import requests
        import numpy as np
        from settings import settings
        if distributed():
            jpeg = await self.frames.jpeg(fresh)
            frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                raise ValueError("invalid camera frame")
            return cv2.cvtColor(cv2.resize(frame, (640, 480)), cv2.COLOR_BGR2RGB).tobytes()

        web = settings.get("web_core", {})
        url = "http://{}:{}/api/webcam/snapshot".format(web.get("host", "127.0.0.1"), web.get("port", 80))

        def fetch():
            with requests.get(url, params={"token": os.environ.get("MASTER_TOKEN", "")},
                              timeout=(2, 3), stream=True) as response:
                response.raise_for_status()
                if response.headers.get("Content-Type", "").split(";", 1)[0].strip() != "image/jpeg":
                    raise ValueError("camera_snapshot_not_jpeg")
                data = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    data.extend(chunk)
                    if len(data) > 4 * 1024 * 1024:
                        raise ValueError("camera_snapshot_too_large")
            frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                raise ValueError("camera_snapshot_invalid")
            return cv2.cvtColor(cv2.resize(frame, (640, 480)), cv2.COLOR_BGR2RGB).tobytes()

        return await asyncio.wait_for(asyncio.to_thread(fetch), timeout=6)

    async def _look_at_camera(self, params):
        from pipecat.frames.frames import UserImageRequestFrame, UserImageRawFrame
        self.connector.emit("voice.tool_call", {"name": "look_at_camera", "args": {}})
        try:
            image = await self._read_camera_frame()
            request = UserImageRequestFrame(
                user_id="robot", function_name=params.function_name, tool_call_id=params.tool_call_id,
                append_to_context=True, result_callback=params.result_callback)
            await self.task.queue_frame(UserImageRawFrame(
                image=image, size=(640, 480), format="RGB", request=request, append_to_context=True))
            self.connector.emit("voice.tool_result", {"name": "look_at_camera", "result": {"status": "success"}})
        except Exception:
            self.connector.emit("voice.tool_result", {
                "name": "look_at_camera", "result": {"status": "error", "message": "camera_frame_unavailable"}})
            await params.result_callback({"status": "error", "message": "camera_frame_unavailable"})

    async def _close_pipeline(self):
        if self.task:
            await self.task.cancel()
            self.task = None
        if self.audio_in:
            await self.audio_in.close_device()
        if self.audio_out:
            await self.audio_out.close_device()
        if self.ollama:
            await self.ollama.close()
            self.ollama = None
        if self.llm_client:
            await self.llm_client.close()
            self.llm_client = None

    async def close(self):
        if self.detector:
            self.detector.stop()
        await self._close_pipeline()
        if self.detector_thread:
            await asyncio.to_thread(self.detector_thread.join, 5)
            if self.detector_thread.is_alive():
                raise RuntimeError("wake_word_cleanup_failed")
