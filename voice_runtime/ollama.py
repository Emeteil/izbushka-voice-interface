import asyncio
import os
import socket


class ManagedOllama:
    def __init__(self):
        self.process = None
        self.puller = None

    async def start(self, binary, models, model):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", 11435)) == 0:
                raise RuntimeError("managed_ollama_port_in_use")
        env = dict(os.environ, OLLAMA_HOST="127.0.0.1:11435", OLLAMA_MODELS=models,
                   OLLAMA_NO_CLOUD="1", OLLAMA_NUM_PARALLEL="1", OLLAMA_CONTEXT_LENGTH="4096")
        self.process = await asyncio.create_subprocess_exec(binary, "serve", env=env)
        for _ in range(100):
            if self.process.returncode is not None:
                raise RuntimeError("managed_ollama_failed")
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", 11435)
                writer.close()
                await writer.wait_closed()
                break
            except OSError:
                await asyncio.sleep(0.1)
        else:
            raise RuntimeError("managed_ollama_timeout")
        await self.ensure_model(binary, model, env)

    async def ensure_model(self, binary, model, env):
        self.puller = await asyncio.create_subprocess_exec(
            binary, "show", model, env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(self.puller.wait(), timeout=20)
        if self.puller.returncode == 0:
            return
        self.puller = await asyncio.create_subprocess_exec(binary, "pull", model, env=env)
        await asyncio.wait_for(self.puller.wait(), timeout=1800)
        if self.puller.returncode:
            raise RuntimeError("managed_ollama_model_failed")

    async def close(self):
        for process in (self.puller, self.process):
            if process and process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=5)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
