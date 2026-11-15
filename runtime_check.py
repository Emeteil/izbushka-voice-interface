from importlib import import_module
import sys


def check():
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("voice-interface requires Python 3.12")
    modules = ["voice_runtime.audio", "pipecat.pipeline.worker", "pipecat.workers.runner",
               "pipecat.services.google.gemini_live.llm", "pipecat.services.openai.realtime.llm",
               "pipecat.services.whisper.stt", "pipecat.services.piper.tts", "gemini_engine",
               "openwakeword", "onnxruntime"]
    for module in modules:
        import_module(module)


if __name__ == "__main__":
    check()
