import asyncio

import pytest

from voice_runtime.ollama import ManagedOllama


@pytest.mark.parametrize("cached", [True, False])
def test_cached_model_does_not_require_a_network_pull(monkeypatch, cached):
    calls = []

    class Process:
        def __init__(self, code):
            self.returncode = code

        async def wait(self):
            return self.returncode

    async def spawn(*args, **kwargs):
        calls.append(args[1])
        return Process(0 if args[1] == "pull" or cached else 1)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    asyncio.run(ManagedOllama().ensure_model("ollama", "qwen3:4b", {}))
    assert calls == (["show"] if cached else ["show", "pull"])
