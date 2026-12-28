import asyncio
import signal
from importlib import import_module


async def run():
    from settings import settings, va
    from voice_link import VoiceLink
    from voice_runtime.media import distributed
    from voice_runtime.messaging import bridge
    if distributed():
        await bridge.start(va)
    for module in ("get_current_time", "set_emotion", "search_knowledge", "documents", "get_contacts"):
        import_module("external_tools." + module)

    if distributed():
        from external_tools.set_emotion import load_catalog
        await load_catalog()
    web = settings.get("web_core", {})
    link = VoiceLink("ws://{}:{}/api/voice/link?token={}".format(
        web.get("host", "127.0.0.1"), web.get("port", 80), settings.get("MASTER_TOKEN", "")))
    if not distributed():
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
    if not distributed():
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
        if distributed():
            await bridge.stop()
        else:
            link.stop()


if __name__ == "__main__":
    asyncio.run(run())
