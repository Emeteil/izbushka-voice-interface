from voice_runtime.context_window import dialogue_window


def test_context_window_preserves_complete_tool_exchange_and_system_prompt():
    messages = [
        {"role": "system", "content": "Робот"},
        {"role": "user", "content": "Старый вопрос"},
        {"role": "assistant", "content": "Старый ответ"},
        {"role": "user", "content": "Новый вопрос"},
        {"role": "assistant", "tool_calls": [{"id": "call-1"}]},
        {"role": "tool", "tool_call_id": "call-1", "content": "Данные"},
        {"role": "assistant", "content": "Новый ответ"},
    ]
    result = dialogue_window(messages, 1)
    assert result == [messages[0], *messages[3:]]
    assert len(messages) == 7


def test_image_message_does_not_count_as_another_speakers_turn():
    messages = [{"role": "user", "content": "Что на камере?"},
                {"role": "user", "content": [{"type": "image_url"}]},
                {"role": "assistant", "content": "Человек"}]
    assert dialogue_window(messages, 1) == messages
