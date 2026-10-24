import sounddevice as sd
import numpy as np
import queue
import base64
import threading
from typing import Optional, Any
from scipy.signal import resample
from ..audio import BaseAudioOutputHandler


class DefaultSpeakerHandler(BaseAudioOutputHandler):
    def __init__(self, sample_rate: int = 24000, audio_lock: Optional[threading.RLock] = None):
        self._rate = sample_rate
        self._device_rate = sample_rate
        self.output_queue = queue.Queue()
        self.output_buffer = bytearray()
        self.buffer_lock = threading.Lock()
        self.is_running = False
        self.stream: Optional[sd.OutputStream] = None
        self._audio_lock = audio_lock if audio_lock is not None else threading.RLock()

    @property
    def rate(self) -> int:
        return self._rate

    def _detect_sample_rate(self) -> int:
        for rate in [self._rate, 44100, 48000]:
            try:
                sd.check_output_settings(samplerate=rate, channels=1, dtype='int16')
                return int(rate)
            except Exception:
                continue
        try:
            info = sd.query_devices(kind='output')
            return int(info['default_samplerate'])
        except Exception:
            return self._rate

    def start(self) -> None:
        self._device_rate = self._detect_sample_rate()
        if self._device_rate != self._rate:
            print(f"[Audio Out] Устройство не поддерживает {self._rate} Hz. "
                  f"Используется {self._device_rate} Hz с ресемплированием.")

        print(f"[Audio Out] Starting speaker stream (rate={self._device_rate})...")
        self.is_running = True
        try:
            blocksize = int(512 * self._device_rate / self._rate)
            with self._audio_lock:
                self.stream = sd.OutputStream(
                    samplerate=self._device_rate,
                    channels=1,
                    dtype='int16',
                    callback=self._callback,
                    blocksize=blocksize
                )
                self.stream.start()
        except Exception as e:
            print(f"[Audio Out] Failed to start speaker: {e}")

    def _callback(self, outdata: np.ndarray, frames: int, time: Any, status: sd.CallbackFlags) -> None:
        while True:
            try:
                chunk = self.output_queue.get_nowait()
                with self.buffer_lock:
                    self.output_buffer.extend(chunk)
            except queue.Empty:
                break

        needed_bytes = frames * 2

        with self.buffer_lock:
            if len(self.output_buffer) >= needed_bytes:
                data = self.output_buffer[:needed_bytes]
                self.output_buffer = self.output_buffer[needed_bytes:]
                outdata[:] = np.frombuffer(data, dtype='int16').reshape(-1, 1)
            else:
                data_len = len(self.output_buffer)
                data = self.output_buffer + b"\x00" * (needed_bytes - data_len)
                self.output_buffer = bytearray()
                outdata[:] = np.frombuffer(data, dtype='int16').reshape(-1, 1)

    def play_chunk(self, b64_data: str) -> None:
        if self.is_running:
            raw_data = base64.b64decode(b64_data)
            if self._device_rate != self._rate:
                audio = np.frombuffer(raw_data, dtype='int16')
                num_samples = int(len(audio) * self._device_rate / self._rate)
                audio = resample(audio, num_samples).astype(np.int16)
                raw_data = audio.tobytes()
            self.output_queue.put(raw_data)

    def clear_output(self) -> None:
        with self.buffer_lock:
            self.output_buffer = bytearray()
        while not self.output_queue.empty():
            try:
                self.output_queue.get_nowait()
            except BaseException:
                break

    def stop(self) -> None:
        self.is_running = False
        if self.stream:
            with self._audio_lock:
                self.stream.stop()
                self.stream.close()
                self.stream = None
        self.clear_output()
