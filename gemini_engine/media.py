from abc import ABC, abstractmethod
from typing import Optional, Tuple


class BaseMediaHandler(ABC):
    @property
    @abstractmethod
    def rate(self) -> float:
        pass

    @abstractmethod
    def get_chunk(self) -> Optional[Tuple[str, str]]:
        """
        (mime_type, base64_data)
        Пример: ("image/jpeg", "base64_encoded_string")
        """
        pass

    @abstractmethod
    def close(self) -> None:
        pass
