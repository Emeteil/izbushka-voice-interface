import asyncio
import json
import os
import uuid

from .media import audio


class VoiceBus:
    def __init__(self):
        self.nc = None
        self.turn = None
        self.prefix = "robot." + os.getenv("ROBOT_INSTANCE", "local") + ".v1."
        self.calls = {}

    async def start(self, connector):
        import nats
        self.loop = asyncio.get_running_loop()
        self.nc = await nats.connect(os.environ["ROBOT_BUS_URL"], inbox_prefix="_INBOX.voice-interface",
                                     max_reconnect_attempts=-1)
        self.audio_task = asyncio.create_task(audio.connect(self))

        async def command(msg):
            action = msg.subject.split(".")[-1]
            data = json.loads(msg.data)
            if action == "trigger":
                await connector.trigger()
                result = {"ok": True}
            elif action == "wake_word" and connector.mode != "wake_word":
                result = {"ok": False, "error": "wake_word_unavailable"}
            elif action == "get":
                result = connector.snapshot()
            else:
                if action == "stop":
                    data = {"enabled": False}
                data.setdefault("request_id", uuid.uuid4().hex)
                result = await connector.command(data)
            await msg.respond(json.dumps(result).encode())

        for name in ("control", "trigger", "stop", "wake_word", "get"):
            await self.nc.subscribe(self.prefix + "voice." + name, cb=command)
        connector.emit = self.emit
        connector.publish()

    async def stop(self):
        self.audio_task.cancel()
        await asyncio.gather(self.audio_task, return_exceptions=True)
        await self.nc.close()

    async def request(self, topic, data):
        if not self.nc or not self.nc.is_connected:
            return {}
        from nats.errors import Error
        try:
            msg = await self.nc.request(self.prefix + topic, json.dumps(data).encode(), timeout=1)
            return json.loads(msg.data)
        except (Error, asyncio.TimeoutError):
            return {}

    def reaction(self, data):
        topic = "face.sequence" if "steps" in data else "face.react"
        data = dict(data, turn_id=self.turn)
        future = asyncio.run_coroutine_threadsafe(self.request(topic, data), self.loop)
        return future.result(timeout=2) or {"status": "unavailable"}

    def emit(self, event, data):
        if not self.nc.is_connected:
            return
        if event == "voice.turn":
            if data["kind"] in ("user_started", "interrupted", "wake"):
                self.turn = uuid.uuid4().hex
            data = dict(data, turn_id=self.turn)
            if data["kind"] in ("output_stopped", "finished"):
                self.turn = None
        if event in ("voice.tool_call", "voice.tool_result"):
            name = data["name"]
            if name in ("set_emotion", "play_expression_sequence"):
                return
            if event == "voice.tool_call":
                key = data.get("call_id") or uuid.uuid4().hex
                self.calls[key] = (name, self.turn)
                kind = "started"
            else:
                key = data.get("call_id") or next((k for k, item in self.calls.items() if item[0] == name), None)
                if key not in self.calls:
                    return
                result = data.get("result")
                kind = result.get("status", "success") if isinstance(result, dict) else "success"
                if kind == "error":
                    kind = "failed"
            data = dict(name=name, call_id=key, kind=kind, turn_id=self.calls[key][1])
            if kind != "started":
                del self.calls[key]
            event = "voice.tool"
        payload = json.dumps(data).encode()
        asyncio.run_coroutine_threadsafe(self.nc.publish(self.prefix + event, payload), self.loop)


bridge = VoiceBus()
