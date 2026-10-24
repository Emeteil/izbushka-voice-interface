import json
import os
from datetime import datetime
from typing import List, Dict, Any
import uuid


class MemoryManager:
    file_path: str
    log_messages: bool
    history: List[Dict[str, Any]]

    def __init__(self, file_path: str = "memory.json", log_messages: bool = True) -> None:
        self.file_path = file_path
        self.log_messages = log_messages
        self.history = self.load()

    def load(self) -> List[Dict[str, Any]]:
        if os.path.exists(self.file_path):
            try:
                with open(self.file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except BaseException:
                return []
        return []

    def save(self) -> None:
        try:
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump(self.history[-50:], f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[Memory] Save error: {e}")

    def add_message(self, role: str, text: str) -> None:
        if not self.log_messages:
            return
        msg_id = str(uuid.uuid4())
        self.history.append({"id": msg_id, "role": role, "content": text})
        self.save()

    def add_summary(self, summary_text: str) -> None:
        summaries = [msg for msg in self.history if msg.get("role") == "system" and "СВОДКА" in msg.get("content", "")]
        msg_id = str(uuid.uuid4())
        self.history = summaries + [{"id": msg_id, "role": "system",
                                     "content": (
                                         f"СВОДКА ДИАЛОГА ({datetime.now().strftime('%Y-%m-%d %H:%M')}): "
                                         f"{summary_text}"
                                     )}]
        self.save()

    def update_message(self, msg_id: str, new_content: str) -> bool:
        for msg in self.history:
            if msg.get("id") == msg_id:
                msg["content"] = new_content
                self.save()
                return True
        return False

    def delete_message(self, msg_id: str) -> bool:
        original_length = len(self.history)
        self.history = [msg for msg in self.history if msg.get("id") != msg_id]
        if len(self.history) != original_length:
            self.save()
            return True
        return False

    def get_context_string(self) -> str:
        if not self.history:
            return "История разговоров пуста."

        context = "КОНТЕКСТ ПРЕДЫДУЩИХ ВСТРЕЧ / СВОДКА:\n"
        for msg in self.history[-15:]:
            role = "Ты" if msg["role"] == "assistant" else ("Юзер" if msg["role"] == "user" else "Система")
            context += f"- {role}: {msg['content']}\n"
        return context

    def get_full_history_log(self) -> str:
        lines = []
        for msg in self.history[-10:]:
            role = "AI" if msg["role"] == "assistant" else "User"
            content = msg["content"][:100] + "..." if len(msg["content"]) > 100 else msg["content"]
            lines.append(f"[{role}] {content}")
        return "\n".join(lines)
