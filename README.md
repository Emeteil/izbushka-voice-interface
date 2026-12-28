# Голосовой интерфейс Робота

Мультимодальный голосовой сервис: **Pipecat 1.15.0 / Python 3.12**, Gemini Live, OpenAI Realtime, Whisper/OpenRouter/Piper и локальная Ollama. `gemini_engine` сохранён как вручную выбираемый движок с wake word. Модель по умолчанию выключена.

Окружение Python 3.12 и зависимости устанавливает оркестратор до переключения релиза. Сам сервис не скачивает Python и не перезапускает себя в другом окружении. Для ручной установки: `python3.12 -m venv .venv`, затем `.venv/bin/python -m pip install -r requirements.txt` и `.venv/bin/python -m pip install --no-deps openwakeword==0.6.0`. Проверка: `.venv/bin/python runtime_check.py`.

## Связь между сервисами

Оркестратор передаёт адрес Core NATS через `ROBOT_BUS_URL` и идентификатор установки через `ROBOT_INSTANCE`. Управление доступно через `voice.get`, `voice.control`, `voice.trigger`, `voice.stop` и `voice.wake_word`.

1. Камерой и звуковыми устройствами владеет `robot-media`. Команда `camera.snapshot` возвращает JPEG и метку времени. Команда `media.audio` выдаёт одноразовый билет на локальный поток PCM.
2. Каталог эмоций доступен через `face.catalog.get`. Инструменты модели используют `face.react` и `face.sequence`.
3.  **Контекстная память**: Реализовано автоматическое сохранение выжимки диалогов в JSON для поддержания истории взаимодействий в будущих сессиях.
4.  **Фоновое распознавание (Wake Word)**: Детектирование слова-активатора с использованием [openWakeWord](https://github.com/dscripka/openWakeWord).

## Зависимости и сабмодули

Проект построен на основе следующих внешних компонентов:
*   [gemini_engine](https://github.com/Emeteil/gemini_engine) - базовый движок для регистрации инструментов и потоковой передачи данных в Gemini.
*   [wake_word](https://github.com/Emeteil/wake_word/) - оболочка для управления системой распознавания триггерных слов.
