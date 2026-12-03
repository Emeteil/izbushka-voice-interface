from openai import AsyncOpenAI, DefaultAsyncHttpxClient
from websockets.asyncio.client import connect as websocket_connect
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService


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


class ProxyOpenAIRealtimeLLMService(OpenAIRealtimeLLMService):
    """OpenAI Realtime LLM service that routes the WebSocket through a proxy.

    Pipecat's stock ``OpenAIRealtimeLLMService._connect`` dials
    ``wss://api.openai.com/v1/realtime`` directly. In environments where all
    outbound traffic to the OpenAI API must go through a proxy, that direct
    connection is rejected (HTTP 403). Overriding ``_connect`` to pass the
    configured ``proxy`` to websockets reproduces the routing used by
    ``ProxyOpenAILLMService`` for the chat-completions path.
    """

    def __init__(self, *, proxy, **kwargs):
        self._voice_proxy = proxy
        super().__init__(**kwargs)

    async def _connect(self):
        try:
            if self._websocket:
                # Here we assume that if we have a websocket, we are connected. We
                # handle disconnections in the send/recv code paths.
                return
            self._websocket = await websocket_connect(
                uri=self.base_url,
                additional_headers=await self._auth_headers(),
                proxy=self._voice_proxy,
            )
            self._receive_task = self.create_task(self._receive_task_handler())
        except Exception as e:
            await self.push_error(error_msg=f"Error connecting: {e}", exception=e)
            self._websocket = None
