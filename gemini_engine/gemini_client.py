import asyncio
import json
import websockets
import time
from typing import Dict, Any, Optional, Callable, List
from .tools.base import BaseTool
from .media import BaseMediaHandler
import threading


class GeminiClient:
    api_key: str
    system_prompt: str
    memory: Any
    model_name: str
    verbose: bool
    on_message: Optional[Callable[[str], None]]
    on_tool_call: Optional[Callable[[str, Dict[str, Any]], None]]
    on_tool_result: Optional[Callable[[str, Any], None]]
    on_error: Optional[Callable[[Any], None]]
    on_error: Optional[Callable[[Any], None]]
    on_connect: Optional[Callable[[], None]]
    on_disconnect: Optional[Callable[[], None]]
    on_ready: Optional[Callable[[], None]]
    url: str
    proxy: Optional[str]
    media_handler: Optional[BaseMediaHandler]
    ws: Optional[websockets.WebSocketClientProtocol]
    tools: Dict[str, BaseTool]
    is_connected: bool
    loop: Optional[asyncio.AbstractEventLoop]
    audio_in: Optional[Any]
    audio_out: Optional[Any]

    def __init__(
            self,
            api_key: str,
            system_prompt: str,
            model_name: str = "gemini-2.5-flash-native-audio-preview-12-2025",
            base_url: Optional[str] = None,
            memory: Any = None,
            media_handler: Optional[BaseMediaHandler] = None,
            proxy: Optional[str] = None,
            silence_timeout: Optional[float] = None,
            enable_ducking: bool = False) -> None:
        self.api_key = api_key
        self.system_prompt = system_prompt
        self.memory = memory
        self.model_name = model_name
        self.verbose = True
        self.on_message = None
        self.on_tool_call = None
        self.on_tool_result = None
        self.on_tool_result = None
        self.on_error = None
        self.on_connect = None
        self.on_disconnect = None
        self.on_ready = None
        self.media_handler = media_handler
        self.proxy = proxy

        if base_url:
            self.url = f"{base_url}?key={self.api_key}"
        else:
            self.url = (
                "wss://generativelanguage.googleapis.com/ws/"
                "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
                f"?key={self.api_key}"
            )

        self.ws = None
        self.tools: Dict[str, BaseTool] = {}
        self.is_connected = False
        self.loop = None
        self.audio_in = None
        self.audio_out = None
        self.silence_timeout = silence_timeout
        self._last_activity = time.time()
        self.enable_ducking = enable_ducking
        self._ducking_timer: Optional[asyncio.TimerHandle] = None

    def _set_ducking(self, muted: bool) -> None:
        if self.audio_in and hasattr(self.audio_in, 'is_muted'):
            self.audio_in.is_muted = muted

    def _log(self, msg: str) -> None:
        if self.verbose and self.on_message:
            self.on_message(f"[Client] {msg}")

    def register_tool(self, tool: BaseTool) -> None:
        self.tools[tool.name] = tool

    def get_tool_declarations(self) -> List[Dict[str, Any]]:
        return [tool.to_declaration() for tool in self.tools.values()]

    async def connect(self) -> None:
        try:
            self._log("Установка соединения с Google...")
            connect_kwargs = {}
            if self.proxy:
                connect_kwargs["proxy"] = self.proxy
                self._log(f"Используется прокси: {self.proxy}")

            self.ws = await websockets.connect(self.url, **connect_kwargs)

            self._log("Соединение установлено. Отправка Setup...")
            setup_msg = {
                "setup": {
                    "model": f"models/{self.model_name}",
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {
                            "voiceConfig": {
                                "prebuiltVoiceConfig": {
                                    "voiceName": "Charon"
                                }
                            }
                        }
                    },
                    "systemInstruction": {
                        "parts": [{"text": self.system_prompt}]
                    },
                    "tools": [{"functionDeclarations": self.get_tool_declarations()}]
                }
            }
            await self.ws.send(json.dumps(setup_msg))
            async for message in self.ws:
                data = json.loads(message)
                if "setupComplete" in data:
                    self._log("Аккредитация завершена. Live Engine готов.")
                    self.is_connected = True
                    if self.on_ready:
                        self.on_ready()
                    break
            asyncio.create_task(self._receive_loop())
            asyncio.create_task(self._send_audio_loop())
            if self.silence_timeout:
                self._last_activity = time.time()
                asyncio.create_task(self._silence_check_loop())
            if getattr(self, 'media_handler', None):
                asyncio.create_task(self._send_media_loop())
        except Exception as e:
            if self.on_error:
                self.on_error(e)
            if self.on_disconnect:
                self.on_disconnect()

    async def _receive_loop(self) -> None:
        try:
            async for message in self.ws:
                self._last_activity = time.time()
                data = json.loads(message)
                if "serverContent" in data:
                    content = data["serverContent"]
                    if "userTurn" in content:
                        for part in content["userTurn"].get("parts", []):
                            if "text" in part:
                                text = part["text"]
                                if self.memory:
                                    self.memory.add_message("user", text)
                                if self.on_message:
                                    self.on_message(f"User: {text}")
                    if "modelTurn" in content:
                        has_audio = False
                        for part in content["modelTurn"].get("parts", []):
                            if "inlineData" in part:
                                has_audio = True
                                if getattr(self, "audio_out", None):
                                    self.audio_out.play_chunk(part["inlineData"]["data"])
                            if "text" in part:
                                text = part["text"]
                                if self.memory:
                                    self.memory.add_message("assistant", text)
                                if self.on_message:
                                    self.on_message(text)
                        if has_audio and self.enable_ducking:
                            self._set_ducking(True)
                    if "turnComplete" in content or "interrupted" in content:
                        if self.enable_ducking:
                            self._set_ducking(False)
                    if "interrupted" in content:
                        if getattr(self, "audio_out", None):
                            self.audio_out.clear_output()

                if "toolCall" in data:
                    for fc in data["toolCall"].get("functionCalls", []):
                        name, args, call_id = fc["name"], fc.get("args", {}), fc["id"]
                        if self.on_tool_call:
                            self.on_tool_call(name, args)
                        if name in self.tools:
                            try:
                                result = self.tools[name].execute(**args)
                                await self.send_tool_response(call_id, result)
                                if self.on_tool_result:
                                    self.on_tool_result(name, result)
                            except Exception as e:
                                await self.send_tool_response(call_id, {"error": str(e)})
                if "error" in data:
                    if self.on_error:
                        self.on_error(data["error"])
        except Exception as e:
            was_connected = self.is_connected
            self.is_connected = False
            if self.on_error:
                self.on_error(e)
            if was_connected and self.on_disconnect:
                self.on_disconnect()

    async def _send_audio_loop(self) -> None:
        while self.is_connected:
            if self.audio_in:
                chunk = self.audio_in.get_chunk()
                if chunk:
                    try:
                        msg = {"realtimeInput": {"mediaChunks": [{"mimeType": "audio/pcm;rate=16000", "data": chunk}]}}
                        await self.ws.send(json.dumps(msg))
                    except BaseException:
                        break
            await asyncio.sleep(0.01)

    async def _silence_check_loop(self) -> None:
        while self.is_connected:
            if time.time() - self._last_activity > self.silence_timeout:
                self._log(f"Превышено максимальное время тишины ({self.silence_timeout}с). Отключение...")
                asyncio.create_task(self.disconnect())
                break
            await asyncio.sleep(1)

    async def send_tool_response(self, call_id: str, result: Any) -> None:
        msg = {"toolResponse": {"functionResponses": [{"id": call_id, "response": {"result": result}}]}}
        await self.ws.send(json.dumps(msg))

    async def disconnect(self) -> None:
        was_connected = self.is_connected
        self.is_connected = False
        if hasattr(self, 'media_handler') and self.media_handler and hasattr(self.media_handler, 'close'):
            self.media_handler.close()
        if self.ws:
            try:
                await self.ws.close()
            except BaseException:
                pass
        if was_connected and self.on_disconnect:
            self.on_disconnect()

    async def _send_media_loop(self) -> None:
        while self.is_connected:
            if self.media_handler:
                chunk = self.media_handler.get_chunk()
                if chunk:
                    mime_type, data = chunk
                    try:
                        self._log(f"Медиа кадр отправлен ({mime_type})")
                        msg = {"realtimeInput": {"mediaChunks": [{"mimeType": mime_type, "data": data}]}}
                        await self.ws.send(json.dumps(msg))
                    except BaseException:
                        break
                await asyncio.sleep(self.media_handler.rate)
            else:
                break

    def start(self, audio_in: Any, audio_out: Any) -> None:
        self.audio_in = audio_in
        self.audio_out = audio_out
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self._run_event_loop, daemon=True).start()

    def _run_event_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self.connect())
        self.loop.run_forever()
