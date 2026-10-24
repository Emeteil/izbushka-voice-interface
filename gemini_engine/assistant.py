import asyncio
from datetime import datetime
from typing import Optional, List, Callable, Any
from .gemini_client import GeminiClient
from .audio import BaseAudioInputHandler, BaseAudioOutputHandler
from .handlers import DefaultMicHandler, DefaultSpeakerHandler
from .memory import MemoryManager
from .tools.system import HangUp
from .media import BaseMediaHandler


class GeminiVA:
    api_key: str
    system_prompt: str
    model_name: str
    base_url: Optional[str]
    proxy: Optional[str]
    verbose: bool
    use_memory: bool
    media_handler: Optional[BaseMediaHandler]
    memory: Optional[MemoryManager]
    audio_in: Optional[BaseAudioInputHandler]
    audio_out: Optional[BaseAudioOutputHandler]
    audio_lock: Optional[Any]
    client: Optional[GeminiClient]
    is_running: bool
    silence_timeout: Optional[float]
    external_tools: List[Any]
    on_log: Optional[Callable[[str], None]]
    on_status_change: Optional[Callable[[str], None]]
    on_message: Optional[Callable[[str, str], None]]
    on_tool_call: Optional[Callable[[str, dict], None]]
    on_tool_result: Optional[Callable[[str, Any], None]]
    on_error: Optional[Callable[[Any], None]]
    on_connect: Optional[Callable[[], None]]
    on_disconnect: Optional[Callable[[], None]]
    _stop_event: asyncio.Event

    def __init__(
            self,
            api_key: str,
            system_prompt: Optional[str] = None,
            model_name: str = "gemini-2.5-flash-native-audio-preview-12-2025",
            base_url: Optional[str] = None,
            memory_path: str = "memory.json",
            log_messages: bool = True,
            verbose: bool = True,
            use_memory: bool = True,
            media_handler: Optional[BaseMediaHandler] = None,
            audio_in: Optional[BaseAudioInputHandler] = None,
            audio_out: Optional[BaseAudioOutputHandler] = None,
            proxy: Optional[str] = None,
            silence_timeout: Optional[float] = None,
            enable_ducking: bool = False,
            audio_lock: Optional[Any] = None) -> None:
        self.api_key = api_key
        self.system_prompt = system_prompt or "You are Gemini, a helpful voice assistant."
        self.model_name = model_name
        self.base_url = base_url
        self.proxy = proxy
        self.verbose = verbose
        self.use_memory = use_memory
        self.media_handler = media_handler
        self.audio_in = audio_in
        self.audio_out = audio_out
        self.audio_lock = audio_lock

        self.memory = MemoryManager(file_path=memory_path, log_messages=log_messages) if use_memory else None
        self.client = None
        self.is_running = False
        self.silence_timeout = silence_timeout
        self.enable_ducking = enable_ducking
        self.external_tools = []

        self.on_log = None
        self.on_status_change = None
        self.on_message = None
        self.on_tool_call = None
        self.on_tool_result = None
        self.on_error = None
        self.on_connect = None
        self.on_disconnect = None

        self._stop_event = asyncio.Event()

    def _log(self, text: str) -> None:
        if not self.verbose:
            return
        time_str = datetime.now().strftime("%H:%M:%S")
        msg = f"[{time_str}] {text}"
        if self.on_log:
            self.on_log(msg)
        else:
            print(msg)

    def tool(self, cls: Any) -> Any:
        self.register_tool(cls())
        return cls

    async def run(self) -> None:
        if not self.api_key:
            self._log("Критическая ошибка: API_KEY не предоставлен")
            return

        self._log("Инициализация аудио-системы...")
        try:
            if self.audio_in is None:
                self.audio_in = DefaultMicHandler(audio_lock=self.audio_lock)
            if self.audio_out is None:
                self.audio_out = DefaultSpeakerHandler(audio_lock=self.audio_lock)

            self.audio_in.start()
            self.audio_out.start()
        except Exception as e:
            self._log(f"Ошибка инициализации аудио: {e}")
            if self.on_error:
                self.on_error(str(e))
            return

        self._log("Загрузка контекста...")
        history_context = self.memory.get_context_string() if self.memory else ""
        full_prompt = f"{self.system_prompt}\n\n{history_context}"

        self._log(f"Создание клиента Gemini Live (модель: {self.model_name})...")
        self.client = GeminiClient(
            api_key=self.api_key,
            system_prompt=full_prompt,
            model_name=self.model_name,
            base_url=self.base_url,
            memory=self.memory,
            media_handler=self.media_handler,
            proxy=self.proxy,
            silence_timeout=self.silence_timeout,
            enable_ducking=self.enable_ducking
        )
        self.client.verbose = self.verbose

        self.client.on_message = lambda t: self.on_message(
            "assistant", t) if self.on_message else (
            print(
                f"Assistant: {t}") if self.verbose else None)
        self.client.on_tool_call = self.on_tool_call
        self.client.on_tool_result = self.on_tool_result
        self.client.on_error = self.on_error
        self.client.on_connect = self.on_connect

        def _on_ready() -> None:
            self.is_running = True
            if self.on_status_change:
                self.on_status_change("online")
            self._log("Gemini VA успешно запущен и готов к работе.")

        self.client.on_ready = _on_ready

        def _internal_disconnect() -> None:
            if self.is_running:
                self._log("Соединение с сервисом закрыто/потеряно.")
                self.stop()
            if self.on_disconnect:
                self.on_disconnect()

        self.client.on_disconnect = _internal_disconnect

        hangup_tool = HangUp(on_hangup_callback=self.stop)
        self.client.register_tool(hangup_tool)
        self._log(f"  > Системный инструмент '{hangup_tool.name}' зарегистрирован")

        for tool_instance in self.external_tools:
            self.client.register_tool(tool_instance)
            self._log(f"  > Внешний инструмент '{tool_instance.name}' зарегистрирован")

        self._log("Попытка установки WebSocket соединения...")
        self.client.start(self.audio_in, self.audio_out)

        await self._stop_event.wait()

    def register_tool(self, tool: Any) -> None:
        if self.client:
            self.client.register_tool(tool)
        else:
            self.external_tools.append(tool)

    def stop(self, summary: Optional[str] = None) -> None:
        if not self.is_running:
            return
        self._log("Остановка ассистента...")

        if self.memory and summary:
            self._log(f"Сохранение сводки: {summary[:50]}...")
            self.memory.add_summary(summary)

        if getattr(self, "audio_in", None):
            self.audio_in.stop()
        if getattr(self, "audio_out", None):
            self.audio_out.stop()
        if self.client:
            if self.client.loop and self.client.loop.is_running() and self.client.is_connected:
                asyncio.run_coroutine_threadsafe(self.client.disconnect(), self.client.loop)
        self.is_running = False
        self._stop_event.set()
        if self.on_status_change:
            self.on_status_change("offline")
        self._stop_event = asyncio.Event()
