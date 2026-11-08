import asyncio
import signal
from importlib import import_module

from runtime_bootstrap import runtime_ready, bridge


async def run():
    from settings import settings, va
    from voice_link import VoiceLink
    for module in ("get_current_time", "set_emotion", "search_knowledge", "documents", "get_contacts"):
        import_module("external_tools." + module)

    web = settings.get("web_core", {})
    link = VoiceLink("ws://{}:{}/api/voice/link?token={}".format(
        web.get("host", "127.0.0.1"), web.get("port", 80), settings.get("MASTER_TOKEN", "")))
    va.emit = link.send_event
    loop = asyncio.get_running_loop()
    stopping = asyncio.Event()

    async def control(data):
        result = await va.command(data)
        link.send_event("voice.command_result", result)

    def submit(coroutine):
        asyncio.run_coroutine_threadsafe(coroutine, loop)

    link.on_control = lambda data: submit(control(data))
    link.on_trigger = lambda: submit(va.trigger())
    link.on_stop = lambda: submit(control({"enabled": False}))
    link.on_wake_word_set = lambda enabled: submit(control({"enabled": enabled})) if va.mode == "wake_word" else None
    link.on_connected = lambda: loop.call_soon_threadsafe(va.publish)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *args: loop.call_soon_threadsafe(stopping.set))
    link.start()
    if settings.get("voice", {}).get("enabled", False):
        await va.command({"enabled": True})
    try:
        while not stopping.is_set():
            va.publish()
            try:
                await asyncio.wait_for(stopping.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass
    finally:
        await va.command({"enabled": False})
        link.stop()


if __name__ == "__main__":
    if not runtime_ready():
        bridge()
    else:
        asyncio.run(run())
