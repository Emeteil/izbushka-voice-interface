from pipecat.services.whisper.stt import WhisperSTTService


class CachedWhisperSTTService(WhisperSTTService):
    _loaded = None

    def _load(self):
        key = (self._settings.model, self._device, self._compute_type)
        cached = type(self)._loaded
        if cached and cached[0] == key:
            self._model = cached[1]
            unsupported = self._unsupported_language()
            if unsupported:
                raise ValueError(unsupported)
        else:
            super()._load()
            type(self)._loaded = (key, self._model)
