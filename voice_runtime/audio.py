import asyncio

import sounddevice as sd
from .media import audio, distributed

from pipecat.frames.frames import InputAudioRawFrame
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.base_output import BaseOutputTransport


class SoundInput(BaseInputTransport):
    def __init__(self, params, device=None):
        super().__init__(params)
        self.device = device
        self.stream = None
        self.queue = asyncio.Queue(maxsize=20)
        self.reader = None

    async def start(self, frame):
        await super().start(frame)
        loop = asyncio.get_running_loop()

        def receive(data, frames, timing, status):
            loop.call_soon_threadsafe(self._enqueue, bytes(data))

        if distributed():
            audio.bind(self._enqueue)
        else:
            self.stream = sd.RawInputStream(samplerate=self.sample_rate, channels=1, dtype="int16",
                                            blocksize=self.sample_rate // 50, device=self.device, callback=receive)
            self.stream.start()
        await self.set_transport_ready(frame)
        self.reader = asyncio.create_task(self._read())

    def _enqueue(self, data):
        if self.queue.full():
            self.queue.get_nowait()
        self.queue.put_nowait(data)

    async def _read(self):
        while True:
            data = await self.queue.get()
            await self.push_audio_frame(InputAudioRawFrame(data, self.sample_rate, 1))

    async def close_device(self):
        audio.unbind(self._enqueue)
        if self.reader:
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
            self.reader = None
        if self.stream:
            self.stream.abort()
            self.stream.close()
            self.stream = None

    async def stop(self, frame):
        await self.close_device()
        await super().stop(frame)

    async def cancel(self, frame):
        await self.close_device()
        await super().cancel(frame)

    async def cleanup(self):
        await self.close_device()
        await super().cleanup()


class SoundOutput(BaseOutputTransport):
    def __init__(self, params, device=None):
        super().__init__(params)
        self.device = device
        self.stream = None

    async def start(self, frame):
        await super().start(frame)
        if not distributed():
            self.stream = sd.RawOutputStream(samplerate=self.sample_rate, channels=1, dtype="int16", device=self.device)
            self.stream.start()
        await self.set_transport_ready(frame)

    async def write_audio_frame(self, frame):
        if distributed():
            if not audio.writer:
                return False
            await asyncio.wait_for(audio.output.put(frame.audio), timeout=1)
            return True
        if self.stream:
            await asyncio.to_thread(self.stream.write, frame.audio)
            return True
        return False

    async def close_device(self):
        if self.stream:
            self.stream.abort()
            self.stream.close()
            self.stream = None

    async def stop(self, frame):
        await super().stop(frame)
        await self.close_device()

    async def cancel(self, frame):
        await super().cancel(frame)
        await self.close_device()

    async def cleanup(self):
        try:
            await super().cleanup()
        finally:
            await self.close_device()
