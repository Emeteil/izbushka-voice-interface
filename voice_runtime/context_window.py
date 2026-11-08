def dialogue_window(messages, max_user_turns=12):
    turns = [index for index, message in enumerate(messages)
             if message.get("role") == "user" and isinstance(message.get("content"), str)]
    limit = max(1, int(max_user_turns))
    if len(turns) <= limit:
        return messages
    cutoff = turns[-limit]
    return [message for message in messages[:cutoff] if message.get("role") == "system"] + messages[cutoff:]
