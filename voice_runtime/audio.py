import asyncio

from .media import audio

from pipecat.frames.frames import InputAudioRawFrame
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.base_output import BaseOutputTransport


class SoundInput(BaseInputTransport):
    def __init__(self, params):
        super().__init__(params)
        self.queue = asyncio.Queue(maxsize=20)
        self.reader = None

    async def start(self, frame):
        await super().start(frame)
        audio.bind(self._enqueue)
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
    async def start(self, frame):
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def write_audio_frame(self, frame):
        if not audio.writer:
            return False
        await asyncio.wait_for(audio.output.put(frame.audio), timeout=1)
        return True

    async def close_device(self):
        audio.clear_output()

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
