import json

from voice_runtime.connector import VoiceConnector
from voice_runtime.transcript import TranscriptJournal


def test_full_dialogue_is_persisted_without_summary_tool(tmp_path):
    connector = VoiceConnector({})
    connector.transcript = TranscriptJournal(tmp_path)
    connector.message("user", "Здравствуйте! Где приёмная комиссия?")
    connector.message("assistant", "Здравствуйте! Сейчас проверю адрес.")
    connector.message("user", "А в субботу она работает?")
    connector.message("assistant", "В субботу", interrupted=True)
    rows = [json.loads(row) for row in next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8").splitlines()]
    assert [row["role"] for row in rows] == ["user", "assistant", "user", "assistant"]
    assert rows[0]["text"] == "Здравствуйте! Где приёмная комиссия?"
    assert rows[-1]["interrupted"] is True
    assert len({row["session_id"] for row in rows}) == 1


def test_empty_transcripts_are_not_saved(tmp_path):
    journal = TranscriptJournal(tmp_path)
    journal.append("assistant", "")
    journal.append("user", None)
    assert not list(tmp_path.glob("*.jsonl"))


def test_existing_dialogue_survives_new_process_session(tmp_path):
    TranscriptJournal(tmp_path).append("user", "Первый разговор")
    TranscriptJournal(tmp_path).append("user", "Второй разговор")
    rows = [json.loads(row) for row in next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    assert rows[0]["session_id"] != rows[1]["session_id"]


def test_unwritable_journal_disables_model(tmp_path):
    tmp_path.joinpath("file").write_text("not a directory")
    connector = VoiceConnector({})
    connector.enabled = True
    connector.transcript = TranscriptJournal(tmp_path / "file")
    connector.message("user", "Не потерять сообщение")
    assert connector.enabled is False
    assert connector.error == "transcript_write_failed"
