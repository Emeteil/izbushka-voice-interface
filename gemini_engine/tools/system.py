from .base import BaseTool
from typing import Optional, Callable, Dict, Any


class HangUp(BaseTool):
    on_hangup_callback: Optional[Callable[[Optional[str]], None]]

    def __init__(self, on_hangup_callback: Optional[Callable[[Optional[str]], None]] = None) -> None:
        self.on_hangup_callback = on_hangup_callback

    @property
    def name(self) -> str:
        return "hang_up"

    @property
    def description(self) -> str:
        return ("Завершить разговор. Вызывай этот инструмент при любой попытке пользователя закончить общение "
                "(например: 'стоп', 'отбой', 'пока', 'хватит', 'выключись'). "
                "Обязательно подготовь содержательную сводку диалога в параметре summary.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "OBJECT",
            "properties": {
                "summary": {
                    "type": "STRING",
                    "description": (
                        "Краткая, но содержательная сводка диалога: основные темы обсуждения, "
                        "принятые решения и важные детали. "
                        "Не ограничивайся парой слов, но и не пиши слишком длинно."
                    )}},
            "required": ["summary"]}

    def execute(self, summary: Optional[str] = None) -> Dict[str, Any]:
        if self.on_hangup_callback:
            self.on_hangup_callback(summary)
        return {"status": "success", "message": "Disconnecting with summary..."}
