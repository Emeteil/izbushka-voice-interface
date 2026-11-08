from pathlib import Path

import yaml


def voice_config():
    root = Path(__file__).resolve().parent.parent
    return yaml.safe_load((root / "settings.yml").read_text(encoding="utf-8"))["voice"]


def test_api_profile_has_price_ceiling():
    config = voice_config()
    profile = config["profiles"]["local"]
    assert config["profile"] in ("local", "free")
    assert config["enabled"] is False
    assert profile["model"]
    assert profile["max_tokens"] == 256
    assert profile["max_user_turns"] == 6
    assert profile["require_proxy"] and profile["vision"]
    assert profile["extra"]["extra_body"]["provider"]["max_price"] == {"prompt": 0.1, "completion": 0.5}


def test_free_profile_cannot_route_to_paid_providers():
    profile = voice_config()["profiles"]["free"]
    assert profile["model"] == "dots-studio/dots-3-note-preview:free"
    assert profile["require_proxy"] and profile["vision"]
    assert profile["extra"]["extra_body"]["provider"]["max_price"] == {"prompt": 0, "completion": 0}


def test_profiles_use_main_prompt_without_diagnostic_override():
    profiles = voice_config()["profiles"]
    assert "diagnostic" not in profiles
    assert all("system_prompt_file" not in profile for profile in profiles.values())
