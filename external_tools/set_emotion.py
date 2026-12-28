from settings import va, settings
from gemini_engine import BaseTool
from typing import Any, Dict, List
from voice_runtime.media import distributed
from voice_runtime.messaging import bridge
import logging
import requests

logger = logging.getLogger("set_emotion")

DEFAULT_EMOTIONS: List[str] = [
    "neutral", "happy", "laughing", "funny", "sad", "angry", "crying",
    "loving", "embarrassed", "surprised", "shocked", "thinking", "winking", "cool",
    "relaxed", "delicious", "kissy", "confident", "sleepy", "silly", "confused",
    "starstruck", "suspicious", "pleading", "sneeze", "dizzy", "knockout", "overdrive",
    "groovy", "feline", "pirate", "detective", "alien", "peekaboo", "eyeroll",
    "hiccups", "melting", "buffering", "lowbattery", "glitch", "lockon", "jackpot",
    "eureka", "freezing", "furious", "butterfly", "party", "stargazing", "fireworks",
]


def _web_core_base_url() -> str:
    web_core = settings.get("web_core", {})
    host = web_core.get("host", "127.0.0.1")
    port = web_core.get("port", 80)
    return f"http://{host}:{port}"


def _fetch_emotion_ids() -> List[str]:
    try:
        response = requests.get(f"{_web_core_base_url()}/api/emotions", timeout=3)
        response.raise_for_status()
        payload = response.json().get("data", {})
        items = payload.get("emotions", [])
        ids = [item["id"] for item in items if isinstance(item, dict) and "id" in item]
        if ids:
            return ids
    except Exception as e:
        logger.warning(f"Failed to fetch emotions from web-core: {e}; using defaults")
    return DEFAULT_EMOTIONS


_EMOTION_IDS = [name for name in DEFAULT_EMOTIONS if name not in ("buffering", "glitch", "lowbattery", "lockon")]


async def load_catalog():
    response = await bridge.request("face.catalog.get", {})
    ids = [item["id"] for item in response.get("emotions", []) if item.get("ai", True)]
    if ids:
        _EMOTION_IDS[:] = ids


@va.tool
class SetEmotion(BaseTool):
    @property
    def name(self) -> str:
        return "set_emotion"

    @property
    def description(self) -> str:
        return ("Короткая реакция лица. Завершается автоматически. "
                "Для акцента в начале ответа выбери speech_start.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "OBJECT",
            "properties": {
                "duration": {"type": "STRING", "enum": ["micro", "short", "normal", "once"]},
                "intensity": {"type": "NUMBER", "description": "Сила выражения от 0.2 до 1"},
                "timing": {"type": "STRING", "enum": ["now", "speech_start", "speech_end"]},
                "emotion": {
                    "type": "STRING",
                    "description": f"ID эмоции. Допустимые значения: {', '.join(_EMOTION_IDS)}.",
                    "enum": list(_EMOTION_IDS),
                }
            },
            "required": ["emotion"],
        }

    def execute(self, emotion: str, duration="normal", intensity=1.0, timing="now") -> Dict[str, Any]:
        if distributed():
            return bridge.reaction(dict(emotion=emotion, duration=duration, intensity=intensity, timing=timing))
        url = f"{_web_core_base_url()}/api/emotions/current"
        headers = {"Authorization": f"Bearer {settings.get('MASTER_TOKEN')}"}
        try:
            response = requests.put(url, headers=headers, json={"emotion": emotion}, timeout=5)
            response.raise_for_status()
            return {"status": "success", "result": response.json()}
        except Exception as e:
            return {"status": "error", "message": str(e)}


if distributed():
    @va.tool
    class PlayExpressionSequence(BaseTool):
        name = "play_expression_sequence"
        description = "По явной просьбе показать от одной до пяти эмоций подряд, суммарно до 15 секунд."

        @property
        def parameters(self):
            step = {"type": "OBJECT", "required": ["emotion", "duration_ms"], "properties": {
                "emotion": {"type": "STRING", "enum": list(_EMOTION_IDS)},
                "duration_ms": {"type": "INTEGER", "description": "От 200 до 5000 мс"},
            }}
            return {"type": "OBJECT", "properties": {"steps": {"type": "ARRAY", "items": step}},
                    "required": ["steps"]}

        def execute(self, steps):
            return bridge.reaction({"steps": steps})
