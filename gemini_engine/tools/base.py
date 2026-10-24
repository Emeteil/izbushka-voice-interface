from abc import ABC, abstractmethod
from typing import Any, Dict


class BaseTool(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        """Имя инструмента, как его будет называть Gemini."""
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """Описание того, что делает инструмент."""
        pass

    @property
    @abstractmethod
    def parameters(self) -> Dict[str, Any]:
        """JSON-схема определения параметров."""
        pass

    @abstractmethod
    def execute(self, **kwargs) -> Any:
        """Логика, выполняемая при вызове инструмента."""
        pass

    def to_declaration(self) -> Dict[str, Any]:
        """Возвращает объявление функции для Gemini API."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters
        }
