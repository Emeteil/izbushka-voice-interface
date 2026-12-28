import asyncio
import signal
from importlib import import_module


async def run():
    from settings import settings, va
    from voice_runtime.messaging import bridge
    await bridge.start(va)
    try:
        await serve(settings, va)
    finally:
        await bridge.stop()


async def serve(settings, va):
    for module in ("get_current_time", "set_emotion", "search_knowledge", "documents", "get_contacts"):
        import_module("external_tools." + module)

    from external_tools.set_emotion import load_catalog
    await load_catalog()
    loop = asyncio.get_running_loop()
    stopping = asyncio.Event()

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *args: loop.call_soon_threadsafe(stopping.set))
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


if __name__ == "__main__":
    asyncio.run(run())
