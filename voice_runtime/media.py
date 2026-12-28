import asyncio
import base64
import json
import os
import struct
import time
from collections import deque


class AudioPort:
    def __init__(self):
        self.writer = None
        self.consumer = None
        self.output = asyncio.Queue(30)

    def bind(self, callback):
        self.consumer = callback

    def unbind(self, callback):
        if self.consumer == callback:
            self.consumer = None

    def clear_output(self):
        while not self.output.empty():
            self.output.get_nowait()

    async def play(self):
        from .messaging import bridge
        import numpy as np
        speaking = False
        while True:
            try:
                data = await asyncio.wait_for(self.output.get(), 0.25)
            except asyncio.TimeoutError:
                if speaking:
                    bridge.emit("voice.turn", {"kind": "output_stopped"})
                    speaking = False
                continue
            if not speaking:
                bridge.emit("voice.turn", {"kind": "output_started"})
                speaking = True
            for offset in range(0, len(data), 960):
                block = data[offset:offset + 960]
                if offset % 4800 == 0:
                    level = float(np.abs(np.frombuffer(block, dtype=np.int16).astype(float)).mean())
                    bridge.emit("voice.level", {"level": min(1, level / 4000)})
                self.writer.write(struct.pack(">H", len(block)) + block)
                await self.writer.drain()
                await asyncio.sleep(len(block) / 48000)

    async def connect(self, bridge):
        while True:
            player = None
            try:
                reply = await bridge.request("media.audio", {})
                if reply.get("port"):
                    reader, self.writer = await asyncio.open_connection("127.0.0.1", reply["port"])
                    self.writer.write(reply["ticket"].encode())
                    player = asyncio.create_task(self.play())
                    while True:
                        block = await reader.readexactly(640)
                        if self.consumer:
                            self.consumer(block)
            except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError):
                pass
            finally:
                if player:
                    player.cancel()
                    await asyncio.gather(player, return_exceptions=True)
                if self.writer:
                    self.writer.close()
                    self.writer = None
                self.clear_output()
            await asyncio.sleep(0.5)


audio = AudioPort()


class LegacyAudio:
    def __init__(self):
        self.blocks = deque(maxlen=8)
        self.is_muted = False

    def receive(self, data):
        if not self.is_muted:
            self.blocks.append(base64.b64encode(data).decode())

    def start(self):
        audio.bind(self.receive)

    def stop(self):
        audio.unbind(self.receive)
        self.blocks.clear()
        audio.clear_output()

    def get_chunk(self):
        return self.blocks.popleft() if self.blocks else None

    def play_chunk(self, data):
        if audio.writer and not audio.output.full():
            audio.output.put_nowait(base64.b64decode(data))

    def clear_output(self):
        audio.clear_output()


class FrameProvider:
    def __init__(self):
        self.epoch = None
        self.sequence = None

    async def jpeg(self, fresh=False):
        from .messaging import bridge
        request = dict(fresh=fresh, after_epoch=self.epoch, after_seq=self.sequence, wait_ms=400)
        reply = await bridge.nc.request(bridge.prefix + "camera.snapshot", json.dumps(request).encode(), timeout=1)
        if not reply.data or time.monotonic() - float(reply.headers["captured"]) > 0.5:
            raise OSError("camera_frame_unavailable")
        self.sequence = int(reply.headers["sequence"])
        self.epoch = reply.headers["epoch"]
        return reply.data


class LegacyCamera:
    rate = 1

    def __init__(self):
        self.current = None
        self.task = asyncio.create_task(self.capture())

    async def capture(self):
        provider = FrameProvider()
        while True:
            try:
                self.current = time.monotonic(), await provider.jpeg()
            except Exception:
                self.current = None
            await asyncio.sleep(1)

    def get_chunk(self):
        if self.current and time.monotonic() - self.current[0] <= 0.5:
            return "image/jpeg", base64.b64encode(self.current[1]).decode()

    def close(self):
        self.task.cancel()


def distributed():
    return bool(os.getenv("ROBOT_BUS_URL"))
