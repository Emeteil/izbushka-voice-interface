import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import platform


RUNTIME_PYTHON = "3.12.12"
PIPECAT_VERSION = "1.15.0"


def runtime_ready():
    try:
        return sys.version_info[:2] == (3, 12) and importlib.metadata.version("pipecat-ai") == PIPECAT_VERSION
    except importlib.metadata.PackageNotFoundError:
        return False


def prepare(root=None):
    root = Path(root or Path(__file__).parent).resolve()
    requirements = root / "requirements.runtime.lock"
    payload = requirements.read_bytes() + (root / "runtime_check.py").read_bytes()
    payload += Path(__file__).read_bytes()
    payload += (RUNTIME_PYTHON + sys.platform + platform.machine()).encode()
    digest = hashlib.sha256(payload).hexdigest()[:20]
    cache = Path(os.environ.get("IZB_VOICE_RUNTIME_DIR", root / "storage" / "runtimes")).resolve()
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / digest
    python = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    marker = target / ".complete"
    lock = cache / (digest + ".lock")
    with lock.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.write(b"0")
            handle.flush()
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.2)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        if marker.exists() and python.exists():
            try:
                subprocess.run([str(python), "-c", "from runtime_bootstrap import runtime_ready; "
                                "assert runtime_ready()"], cwd=root, check=True, timeout=30)
                return python
            except (subprocess.SubprocessError, OSError):
                marker.unlink(missing_ok=True)
        uv = [sys.executable, "-m", "uv"]
        subprocess.run(uv + ["python", "install", RUNTIME_PYTHON], check=True, timeout=600)
        subprocess.run(uv + ["venv", "--clear", "--python", RUNTIME_PYTHON, str(target)], check=True, timeout=90)
        subprocess.run(uv + ["pip", "install", "--python", str(python), "--require-hashes", "-r", str(requirements)],
                       check=True, timeout=1200)
        subprocess.run(uv + ["pip", "install", "--python", str(python), "--no-deps", "openwakeword==0.6.0"],
                       check=True, timeout=120)
        subprocess.run([str(python), "-c", "from openwakeword.utils import download_models; "
                        "download_models(model_names=['alexa'])"], check=True, timeout=180)
        subprocess.run([str(python), "-c", "from openwakeword.model import Model; "
                        "Model(wakeword_models=['alexa'], inference_framework='onnx')"], check=True, timeout=90)
        subprocess.run([str(python), str(root / "runtime_check.py")], check=True, timeout=120)
        temporary = marker.with_suffix(".tmp")
        temporary.write_text(json.dumps({"python": RUNTIME_PYTHON, "pipecat": PIPECAT_VERSION}))
        os.replace(temporary, marker)
        return python


def bridge():
    import asyncio
    from voice_link import VoiceLink
    from voice_runtime.connector import VoiceConnector
    from runtime_config import load_config

    config = load_config()
    web = config.get("web_core", {})
    link = VoiceLink("ws://{}:{}/api/voice/link?token={}".format(
        web.get("host", "127.0.0.1"), web.get("port", 80), os.environ.get("MASTER_TOKEN", "")))
    connector = VoiceConnector(config.get("voice", {}), emit=link.send_event)
    connector.status = "provisioning"
    link.on_connected = connector.publish
    link.start()

    async def install():
        try:
            python = await asyncio.to_thread(prepare)
        except Exception:
            connector.status = "error"
            connector.error = "voice_runtime_install_failed"
            connector.publish()
            return
        link.stop()
        os.execv(str(python), [str(python), str(Path(__file__).parent / "main.py")])

    async def run():
        task = asyncio.create_task(install())
        loop = asyncio.get_running_loop()

        def control(data):
            def respond():
                nonlocal task
                if task.done() and data.get("enabled") is True:
                    connector.status = "provisioning"
                    connector.error = None
                    task = asyncio.create_task(install())
                link.send_event("voice.command_result", {"ok": False, "request_id": data.get("request_id"),
                                                         "error": "voice_runtime_provisioning"})
            loop.call_soon_threadsafe(respond)

        link.on_control = control
        while True:
            connector.publish()
            await asyncio.sleep(5)
            if task.done() and connector.status != "error":
                break

    asyncio.run(run())


if __name__ == "__main__":
    print(prepare())
