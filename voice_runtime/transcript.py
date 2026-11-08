from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import uuid


class TranscriptJournal:
    def __init__(self, directory):
        self.directory = Path(directory)
        self._lock = threading.Lock()
        self.session_id = uuid.uuid4().hex

    def append(self, role, text, interrupted=False):
        if role not in ("user", "assistant") or not isinstance(text, str) or not text.strip():
            return
        now = datetime.now(timezone.utc)
        entry = {"id": uuid.uuid4().hex, "session_id": self.session_id, "timestamp": now.isoformat(),
                 "role": role, "text": text, "interrupted": bool(interrupted)}
        data = (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            target = self.directory / (now.strftime("%Y-%m-%d") + ".jsonl")
            with target.open("ab") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
