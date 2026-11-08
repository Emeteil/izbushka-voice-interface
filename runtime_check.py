from importlib import import_module


def check():
    modules = ["voice_runtime.audio", "pipecat.pipeline.worker", "pipecat.workers.runner",
               "pipecat.services.google.gemini_live.llm", "pipecat.services.openai.realtime.llm",
               "pipecat.services.whisper.stt", "pipecat.services.piper.tts", "gemini_engine",
               "openwakeword", "onnxruntime"]
    for module in modules:
        import_module(module)


if __name__ == "__main__":
    check()
