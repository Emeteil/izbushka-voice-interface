import sounddevice as sd
import numpy as np
import queue
import base64
import threading
from typing import Optional, Any
from scipy.signal import resample
from ..audio import BaseAudioInputHandler


class DefaultMicHandler(BaseAudioInputHandler):
    def __init__(self, sample_rate: int = 16000, audio_lock: Optional[threading.RLock] = None):
        self._rate = sample_rate
        self._device_rate = sample_rate
        self.input_queue = queue.Queue()
        self.is_running = False
        self.is_muted = False
        self.stream: Optional[sd.InputStream] = None
        self._audio_lock = audio_lock if audio_lock is not None else threading.RLock()

    @property
    def rate(self) -> int:
        return self._rate

    def _detect_sample_rate(self) -> int:
        for rate in [self._rate, 44100, 48000]:
            try:
                sd.check_input_settings(samplerate=rate, channels=1, dtype='int16')
                return int(rate)
            except Exception:
                continue
        try:
            info = sd.query_devices(kind='input')
            return int(info['default_samplerate'])
        except Exception:
            return self._rate

    def start(self) -> None:
        self._device_rate = self._detect_sample_rate()
        if self._device_rate != self._rate:
            print(f"[Audio In] Устройство не поддерживает {self._rate} Hz. "
                  f"Используется {self._device_rate} Hz с ресемплированием.")

        print(f"[Audio In] Starting microphone stream (rate={self._device_rate})...")
        self.is_running = True
        self.is_muted = False
        try:
            blocksize = int(1024 * self._device_rate / self._rate)
            with self._audio_lock:
                self.stream = sd.InputStream(
                    samplerate=self._device_rate,
                    channels=1,
                    dtype='int16',
                    callback=self._callback,
                    blocksize=blocksize
                )
                self.stream.start()
        except Exception as e:
            print(f"[Audio In] Failed to start microphone: {e}")

    def _callback(self, indata: np.ndarray, frames: int, time: Any, status: sd.CallbackFlags) -> None:
        if self.is_running and not self.is_muted:
            audio_data = indata.flatten().astype(np.int16)
            if self._device_rate != self._rate:
                num_samples = int(len(audio_data) * self._rate / self._device_rate)
                audio_data = resample(audio_data, num_samples).astype(np.int16)
            self.input_queue.put(base64.b64encode(audio_data.tobytes()).decode('utf-8'))

    def stop(self) -> None:
        self.is_running = False
        if self.stream:
            with self._audio_lock:
                self.stream.stop()
                self.stream.close()
                self.stream = None
        while not self.input_queue.empty():
            self.input_queue.get()

    def get_chunk(self) -> Optional[str]:
        try:
            return self.input_queue.get(timeout=0.01)
        except queue.Empty:
            return None
