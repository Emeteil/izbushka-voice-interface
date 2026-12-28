import threading
import numpy as np
from voice_runtime.media import audio, distributed

from wake_word.detector import WakeWordDetector


class RuntimeWakeWordDetector(WakeWordDetector):
    """WakeWordDetector that can be switched on and off while the process runs.

    Disabled means the microphone is released and detections are dropped; the
    pause()/unpause() calls made around an assistant session keep working and can
    never re-enable a detector that was switched off.
    """

    def __init__(self, *args, enabled: bool = True, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._enabled = enabled
        self._held = False
        self._state_lock = threading.RLock()
        if not enabled:
            self._is_paused = True

    @property
    def enabled(self) -> bool:
        return self._enabled

    def pause(self) -> None:
        with self._state_lock:
            self._held = True
            super().pause()

    def unpause(self) -> None:
        with self._state_lock:
            self._held = False
            if self._enabled:
                super().unpause()

    def set_enabled(self, enabled: bool) -> None:
        with self._state_lock:
            if enabled == self._enabled:
                return
            self._enabled = enabled
            if enabled:
                if not self._held:
                    super().unpause()
                self.logger.info("Wake word включён.")
            else:
                super().pause()
                self.logger.info("Wake word выключен. Микрофон освобождён.")

    def _detect_sample_rate(self):
        return self.SAMPLE_RATE if distributed() else super()._detect_sample_rate()

    def _receive_pcm(self, data):
        if self._is_paused:
            return
        self._pcm.extend(data)
        while len(self._pcm) >= self.CHUNK_SIZE * 2:
            block = self._pcm[:self.CHUNK_SIZE * 2]
            del self._pcm[:self.CHUNK_SIZE * 2]
            self._audio_callback(np.frombuffer(block, dtype=np.int16).reshape(-1, 1), self.CHUNK_SIZE, None, None)

    def _close_stream(self):
        audio.unbind(self._receive_pcm)
        super()._close_stream()

    def _open_stream(self, actual_blocksize: int) -> None:
        with self._state_lock:
            if self._is_paused:
                return
            if distributed():
                self._pcm = bytearray()
                audio.bind(self._receive_pcm)
            else:
                super()._open_stream(actual_blocksize)
