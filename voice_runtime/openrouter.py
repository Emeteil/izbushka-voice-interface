from openai import AsyncOpenAI, DefaultAsyncHttpxClient
from pipecat.services.openai.llm import OpenAILLMService


class ProxyOpenAILLMService(OpenAILLMService):
    def __init__(self, *, proxy, **kwargs):
        self._voice_proxy = proxy
        super().__init__(**kwargs)

    def create_client(self, **kwargs):
        return AsyncOpenAI(
            **kwargs, max_retries=1,
            http_client=DefaultAsyncHttpxClient(proxy=self._voice_proxy, trust_env=False, timeout=90))

    async def cleanup(self):
        try:
            await super().cleanup()
        finally:
            await self._client.close()
