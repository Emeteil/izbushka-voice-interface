from abc import ABC, abstractmethod
from typing import Optional


class BaseAudioInputHandler(ABC):
    @property
    @abstractmethod
    def rate(self) -> int:
        pass

    @abstractmethod
    def start(self) -> None:
        pass

    @abstractmethod
    def stop(self) -> None:
        pass

    @abstractmethod
    def get_chunk(self) -> Optional[str]:
        pass


class BaseAudioOutputHandler(ABC):
    @property
    @abstractmethod
    def rate(self) -> int:
        pass

    @abstractmethod
    def start(self) -> None:
        pass

    @abstractmethod
    def stop(self) -> None:
        pass

    @abstractmethod
    def play_chunk(self, b64_data: str) -> None:
        pass

    @abstractmethod
    def clear_output(self) -> None:
        pass
