import asyncio

from voice_runtime.connector import VoiceConnector


class FakeAdapter:
    instances = []

    def __init__(self, connector):
        self.connector = connector
        self.closed = False
        self.instances.append(self)

    async def run(self):
        self.connector.ready()
        await asyncio.Event().wait()

    async def close(self):
        self.closed = True


def config():
    return {"engine": "pipecat", "profile": "local", "profiles": {"local": {"kind": "local"}}}


def test_default_does_not_construct_or_start_model():
    connector = VoiceConnector(config(), factory=FakeAdapter)
    assert connector.snapshot()["enabled"] is False
    assert connector.snapshot()["status"] == "disabled"
    assert connector._adapter is None


def test_repeated_enable_has_one_session_and_disable_closes_it():
    async def run():
        connector = VoiceConnector(config(), factory=FakeAdapter)
        await connector.command({"enabled": True, "request_id": "one"})
        await asyncio.sleep(0)
        adapter = connector._adapter
        await connector.command({"enabled": True, "request_id": "two"})
        assert connector._adapter is adapter
        assert connector.status == "active"
        await connector.command({"enabled": False})
        assert adapter.closed
        assert connector.status == "disabled"
    asyncio.run(run())


def test_duplicate_old_enable_cannot_reenable_after_disable():
    async def run():
        connector = VoiceConnector(config(), factory=FakeAdapter)
        first = await connector.command({"enabled": True, "request_id": "one"})
        await asyncio.sleep(0)
        await connector.command({"enabled": False})
        assert await connector.command({"enabled": True, "request_id": "one"}) == first
        assert not connector.enabled
        result = await connector.command({"enabled": False, "request_id": "one"})
        assert result["error"] == "request_id_conflict"
    asyncio.run(run())


def test_engine_failure_stays_controllable_and_never_activates_legacy():
    class Broken(FakeAdapter):
        async def run(self):
            raise RuntimeError("secret must not leak")

    async def run():
        connector = VoiceConnector(config(), factory=Broken)
        await connector.command({"enabled": True})
        await asyncio.sleep(0)
        assert connector.status == "error"
        assert not connector.enabled
        assert connector.engine == "pipecat"
        assert "secret" not in connector.error
        await connector.command({"enabled": False})
    asyncio.run(run())


def test_missing_secret_is_reported_without_start(monkeypatch):
    monkeypatch.delenv("VOICE_TEST_KEY", raising=False)
    cfg = config()
    cfg["profiles"]["local"]["api_key_env"] = "VOICE_TEST_KEY"

    async def run():
        connector = VoiceConnector(cfg, factory=FakeAdapter)
        result = await connector.command({"enabled": True})
        assert not result["ok"]
        assert result["error"] == "missing_secret:VOICE_TEST_KEY"
        assert connector._adapter is None
    asyncio.run(run())


def test_legacy_always_uses_wake_word():
    cfg = config()
    cfg.update(engine="gemini_engine", mode="realtime")
    assert VoiceConnector(cfg).mode == "wake_word"


def test_realtime_ignores_legacy_trigger():
    async def run():
        connector = VoiceConnector(config(), factory=FakeAdapter)
        await connector.trigger()
        assert not connector.enabled
    asyncio.run(run())


def test_invalid_boolean_cannot_enable():
    async def run():
        connector = VoiceConnector(config(), factory=FakeAdapter)
        assert not (await connector.command({"enabled": "false"}))["ok"]
        assert not connector.enabled
    asyncio.run(run())


def test_failed_cleanup_blocks_another_model_session():
    class BrokenClose(FakeAdapter):
        async def close(self):
            raise RuntimeError("device still held")

    async def run():
        connector = VoiceConnector(config(), factory=BrokenClose)
        await connector.command({"enabled": True})
        await asyncio.sleep(0)
        result = await connector.command({"enabled": False})
        assert result["ok"] is False
        assert connector.error == "voice_cleanup_failed_restart_required"
        assert not (await connector.command({"enabled": True}))["ok"]
    asyncio.run(run())
