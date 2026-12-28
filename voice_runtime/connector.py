import uuid
import asyncio
import inspect
import logging
import os
import traceback
from collections import OrderedDict


class VoiceConnector:
    def __init__(self, config, emit=None, factory=None):
        self.config = config
        self.emit = emit or (lambda event, data: None)
        self.factory = factory
        self.external_tools = []
        self.memory = None
        self.transcript = None
        self.system_prompt = ""
        self.engine = config.get("engine", "pipecat")
        self.profile = config.get("profile", "gemini_live")
        self.mode = "wake_word" if self.engine == "gemini_engine" else config.get("mode", "realtime")
        self.enabled = False
        self.status = "disabled"
        self.error = None
        self.revision = 0
        self._adapter = None
        self._run_task = None
        self._lock = asyncio.Lock()
        self._results = OrderedDict()
        self._legacy_status = None
        self._legacy_wake = None
        self._close_failed = False

    def tool(self, cls):
        self.external_tools.append(cls())
        return cls

    def snapshot(self):
        profile = self.config.get("profiles", {}).get(self.profile, {})
        return {"protocol_version": 2, "engine": self.engine, "profile": self.profile,
                "model": profile.get("model") if self.engine == "pipecat" else self.config.get("legacy_model"),
                "mode": self.mode, "enabled": self.enabled, "status": self.status,
                "revision": self.revision, "last_error": self.error,
                "wake_word_enabled": self.enabled if self.mode == "wake_word" else None,
                "capabilities": {"enable": True, "wake_word": self.mode == "wake_word",
                                 "trigger": self.mode == "wake_word", "tools": True,
                                 "interruptions": not self.config.get("mute_while_speaking", True),
                                 "vision": self.engine == "gemini_engine" or profile.get("kind") in (
                                     "gemini_live", "openai_realtime") or profile.get("vision", False)}}

    def publish(self):
        self.revision += 1
        self.emit("voice.state", self.snapshot())
        if self.status != self._legacy_status:
            self.emit("voice.status_changed", {"status": self.status})
            self._legacy_status = self.status
        wake = self.enabled if self.mode == "wake_word" else False
        if wake != self._legacy_wake:
            self.emit("voice.wake_word_changed", {"enabled": wake})
            self._legacy_wake = wake

    def validate(self):
        if self.engine not in ("pipecat", "gemini_engine") or self.mode not in ("realtime", "wake_word"):
            raise ValueError("invalid_voice_configuration")
        if self.engine == "gemini_engine":
            secret = "GEMINI_API_KEY"
        else:
            profiles = self.config.get("profiles", {})
            if self.profile not in profiles:
                raise ValueError("unknown_voice_profile")
            profile = profiles[self.profile]
            if profile.get("kind") not in ("gemini_live", "openai_realtime", "local"):
                raise ValueError("invalid_voice_profile_kind")
            secret = profile.get("api_key_env")
            from .network import profile_proxy
            profile_proxy(profile)
        if secret and not os.environ.get(secret):
            raise ValueError("missing_secret:" + secret)

    async def command(self, data):
        request_id = data.get("request_id")
        enabled = data.get("enabled")
        if type(enabled) is not bool:
            return {"ok": False, "error": "enabled_must_be_boolean", "request_id": request_id}
        async with self._lock:
            if request_id in self._results:
                wanted, result = self._results[request_id]
                if wanted != enabled:
                    return {"ok": False, "error": "request_id_conflict", "request_id": request_id}
                return result
            try:
                if enabled != self.enabled or self.status == "error":
                    if enabled:
                        if self._close_failed:
                            raise ValueError("voice_cleanup_failed_restart_required")
                        if self._run_task and not self._run_task.done():
                            await asyncio.gather(self._run_task, return_exceptions=True)
                        self.validate()
                        self.enabled = True
                        self.error = None
                        self.status = "starting"
                        self.publish()
                        self._run_task = asyncio.create_task(self._run())
                    else:
                        self.enabled = False
                        self.status = "stopping"
                        self.publish()
                        if self._run_task:
                            self._run_task.cancel()
                            await asyncio.gather(self._run_task, return_exceptions=True)
                        if self._close_failed:
                            raise ValueError("voice_cleanup_failed_restart_required")
                        self.status = "disabled"
                        self.error = None
                        self.publish()
                result = {"ok": True, "request_id": request_id, "state": self.snapshot()}
            except Exception as exc:
                self.enabled = False
                self.status = "error"
                self.error = str(exc) if isinstance(exc, ValueError) else "voice_control_failed"
                self.publish()
                result = {"ok": False, "request_id": request_id, "error": self.error, "state": self.snapshot()}
            if request_id:
                self._results[request_id] = (enabled, result)
                while len(self._results) > 128:
                    self._results.popitem(last=False)
            return result

    async def _run(self):
        adapter = None
        try:
            if self.factory:
                self._adapter = self.factory(self)
            elif self.engine == "gemini_engine":
                from .legacy import LegacyAdapter
                self._adapter = LegacyAdapter(self)
            else:
                from .pipecat import PipecatAdapter
                self._adapter = PipecatAdapter(self)
            adapter = self._adapter
            await adapter.run()
            if self.enabled:
                raise RuntimeError("unexpected_voice_exit")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            detail = traceback.format_exc()
            for name, value in os.environ.items():
                if value and any(part in name.upper() for part in ("KEY", "TOKEN", "SECRET", "PASSWORD", "PROXY")):
                    detail = detail.replace(value, "[REDACTED]")
            logging.getLogger("voice").error("Voice adapter failed (%s)\n%s", type(exc).__name__, detail)
            self.enabled = False
            self.status = "error"
            self.error = "voice_engine_failed"
            self.publish()
            self.emit("voice.error", {"message": self.error})
        finally:
            if adapter:
                try:
                    await adapter.close()
                except Exception:
                    self._close_failed = True
                    self.enabled = False
                    self.status = "error"
                    self.error = "voice_cleanup_failed_restart_required"
                    self.publish()
            if self._adapter is adapter and not self._close_failed:
                self._adapter = None

    def ready(self):
        self.status = "idle" if self.mode == "wake_word" else "active"
        self.publish()

    async def trigger(self):
        if self.mode != "wake_word":
            return
        await self.command({"enabled": True})
        await asyncio.sleep(0)
        if self._adapter and hasattr(self._adapter, "trigger"):
            self._adapter.trigger()

    async def execute_tool(self, name, arguments):
        if self.mode == "realtime" and name == "hang_up":
            raise ValueError("tool_unavailable")
        tool = next(t for t in self.external_tools if t.name == name)
        key = uuid.uuid4().hex
        self.emit("voice.tool_call", {"name": name, "args": arguments, "call_id": key})
        result = {"status": "error"}
        try:
            value = await asyncio.to_thread(tool.execute, **arguments)
            result = await value if inspect.isawaitable(value) else value
            return result
        finally:
            self.emit("voice.tool_result", {"name": name, "result": result, "call_id": key})

    def message(self, role, text, interrupted=False):
        if not isinstance(text, str) or not text.strip():
            return
        if self.transcript:
            try:
                self.transcript.append(role, text, interrupted)
            except OSError:
                self.enabled = False
                self.status = "error"
                self.error = "transcript_write_failed"
                self.publish()
                if self._run_task:
                    self._run_task.cancel()
                return
        if self.memory:
            self.memory.add_message(role, text)
        self.emit("voice.message", {"role": role, "text": text, "interrupted": interrupted})
