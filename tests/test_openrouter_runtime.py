from types import SimpleNamespace

import pytest

from voice_runtime.network import profile_proxy


def test_proxy_required_and_fallback_is_explicit(monkeypatch):
    config = {"proxy_env": "VOICE_PROXY", "proxy_fallback_env": "OLD_PROXY", "require_proxy": True}
    monkeypatch.delenv("VOICE_PROXY", raising=False)
    monkeypatch.delenv("OLD_PROXY", raising=False)
    with pytest.raises(ValueError, match="missing_voice_proxy"):
        profile_proxy(config)
    monkeypatch.setenv("OLD_PROXY", "http://127.0.0.1:9000")
    assert profile_proxy(config) == "http://127.0.0.1:9000"
    monkeypatch.setenv("VOICE_PROXY", "http://127.0.0.1:9001")
    assert profile_proxy(config) == "http://127.0.0.1:9001"


def test_proxy_service_uses_only_explicit_proxy(monkeypatch):
    from voice_runtime import openrouter
    captured = {}

    def client(**kwargs):
        captured.update(kwargs)
        return "proxied-http-client"

    monkeypatch.setattr(openrouter, "DefaultAsyncHttpxClient", client)
    monkeypatch.setattr(openrouter, "AsyncOpenAI", lambda **kwargs: kwargs)
    service = object.__new__(openrouter.ProxyOpenAILLMService)
    service._voice_proxy = "http://127.0.0.1:9000"
    result = service.create_client(api_key="test", base_url="https://openrouter.ai/api/v1")
    assert captured["proxy"] == service._voice_proxy
    assert captured["trust_env"] is False
    assert result["http_client"] == "proxied-http-client"


def test_openrouter_settings_build_valid_sdk_parameters():
    import asyncio
    import inspect
    from pathlib import Path
    import yaml
    from voice_runtime.openrouter import ProxyOpenAILLMService

    async def run():
        config = yaml.safe_load((Path(__file__).parent.parent / "settings.yml").read_text(encoding="utf-8"))
        profile = config["voice"]["profiles"]["local"]
        service = ProxyOpenAILLMService(
            proxy="http://127.0.0.1:9000", api_key="test-only", base_url=profile["base_url"],
            settings=ProxyOpenAILLMService.Settings(model=profile["model"], extra=profile["extra"]))
        try:
            params = service.build_chat_completion_params({"messages": [{"role": "user", "content": "test"}]})
            inspect.signature(service._client.chat.completions.create).bind(**params)
            assert params["extra_body"]["provider"]["require_parameters"] is True
            assert profile["require_proxy"] is True
            assert profile["vision"] is True
        finally:
            await service._client.close()
    asyncio.run(run())


def test_whisper_weights_are_reused_on_reenable(monkeypatch):
    from voice_runtime.speech import CachedWhisperSTTService, WhisperSTTService
    loaded = []
    model = SimpleNamespace(supported_languages=["ru"])

    def load(service):
        loaded.append(True)
        service._model = model

    monkeypatch.setattr(WhisperSTTService, "_load", load)
    monkeypatch.setattr(CachedWhisperSTTService, "_loaded", None)
    for _ in range(3):
        service = object.__new__(CachedWhisperSTTService)
        service._settings = SimpleNamespace(model="small", language="ru")
        service._device = "cpu"
        service._compute_type = "int8"
        service._load()
        assert service._model is model
    assert loaded == [True]
