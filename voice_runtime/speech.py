import asyncio
from typing import Any

import numpy as np
from pipecat.services.whisper.stt import WhisperSTTService


class CachedWhisperSTTService(WhisperSTTService):
    _loaded = None

    def __init__(
        self,
        *,
        device: str = "cpu",
        compute_type: str = "int8",
        cpu_threads: int = 0,
        num_workers: int = 1,
        beam_size: int = 1,
        **kwargs,
    ):
        self._cpu_threads = cpu_threads
        self._num_workers = num_workers
        self._beam_size = beam_size
        super().__init__(device=device, compute_type=compute_type, **kwargs)

    def _load(self):
        key = (self._settings.model, self._device, self._compute_type,
               self._cpu_threads, self._num_workers)
        cached = type(self)._loaded
        if cached and cached[0] == key:
            self._model = cached[1]
        else:
            from faster_whisper import WhisperModel
            import inspect
            model_name = self._settings.model.value if hasattr(self._settings.model, "value") \
                else self._settings.model
            init = inspect.signature(WhisperModel.__init__)
            kwargs: dict[str, Any] = {
                "device": self._device,
                "compute_type": self._compute_type,
            }
            if "cpu_threads" in init.parameters:
                kwargs["cpu_threads"] = self._cpu_threads
            if "num_workers" in init.parameters:
                kwargs["num_workers"] = self._num_workers
            self._model = WhisperModel(model_name, **kwargs)
            type(self)._loaded = (key, self._model)
        unsupported = self._unsupported_language()
        if unsupported:
            raise ValueError(unsupported)

    async def run_stt(self, audio: bytes):
        if not self._model:
            from pipecat.frames.frames import ErrorFrame
            yield ErrorFrame("Whisper model not available")
            return

        media = self._settings
        language = media.language
        model = self._model
        hotwords = media.hotwords
        initial_prompt = media.initial_prompt

        def transcribe():
            segments, _info = model.transcribe(
                np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0,
                language=language,
                hotwords=hotwords,
                initial_prompt=initial_prompt,
                beam_size=self._beam_size,
            )
            return list(segments)

        segments = await asyncio.to_thread(transcribe)
        threshold = media.no_speech_prob
        text = " ".join(seg.text for seg in segments
                        if threshold is None or seg.no_speech_prob < threshold).strip()
        if text:
            await self._handle_transcription(text, True, language)
            from pipecat.frames.frames import TranscriptionFrame
            from pipecat.utils.time import time_now_iso8601
            yield TranscriptionFrame(text, self._user_id, time_now_iso8601(), language)
