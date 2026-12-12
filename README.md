# Craft Podcast – установка скилла для Claude Code

Скилл превращает видео с YouTube или готовую расшифровку в русский диалог и сохраняет MP3.
Озвучка через OpenRouter использует Gemini Multi-Speaker TTS (`google/gemini-3.8-flash-tts`).
Первого ведущего озвучивает Puck, второго – Kore. Отправка в Telegram необязательна.

## Установка

Нужны Python 3.11+ и FFmpeg с ffprobe. Для генератора достаточно стандартной библиотеки Python.
Выполни команды из корня репозитория.

```bash
# ffmpeg (macOS)
brew install ffmpeg

# ffmpeg (Ubuntu/Debian)
sudo apt install ffmpeg

skill="$HOME/.claude/skills/craft-podcast"
mkdir -p "$skill"
cp SKILL.md tts-generator.py telegram-sender.py "$skill/"
```

Для Codex используй каталог `~/.agents/skills/craft-podcast`.
При обновлении старой установки запускай генератор рядом с `SKILL.md`. Копия в `references/` больше не нужна.

Задай `OPENROUTER_API_KEY` в окружении процесса или добавь строку `OPENROUTER_API_KEY=...`
в личный файл `~/.craft-podcast.env` с правами `600`. Переменная окружения имеет приоритет.
Для другого файла укажи `--env-file /path/to/.env`.

## Первый выпуск

Попроси агента «Сделай подкаст по этому видео» и добавь ссылку или расшифровку.
Сценарий уходит в OpenRouter и Google для платной озвучки. Используй только разрешённые материалы.

Чтобы проверить генератор отдельно, сохрани две реплики в `script.txt` в кодировке UTF-8.

```text
<Person1>Почему нам кажется, что в горах тише?</Person1>
<Person2>Начнём с того, какие звуки остаются в городе.</Person2>
```

Из каталога с генератором выполни

```bash
python3 tts-generator.py script.txt podcast.mp3 --cache-dir .tts-cache
ffprobe -v error -show_entries stream=codec_name,sample_rate,channels,duration podcast.mp3
ffmpeg -v error -xerror -i podcast.mp3 -f null -
```

При обрыве повтори первую команду. Готовые части берутся из локального кеша, в котором хранится речь.
Для новой версии выбери другое имя MP3. Генератор сохраняет существующие файлы.
Голоса, модель и манеру речи можно изменить через `--voice1`, `--voice2`, `--model` и `--instructions`.

## Telegram по желанию

Для ручной отправки MP3 установи `python3 -m pip install "telethon<2"`.
Строка сессии даёт доступ к аккаунту. Создавай её в личном терминале и храни файл с правами `600`.

1. Зайди на https://my.telegram.org → API Development Tools
2. Создай приложение, получи `API_ID` и `API_HASH`
3. Создай сессию Telethon (StringSession):

```python
from telethon.sync import TelegramClient
from telethon.sessions import StringSession

with TelegramClient(StringSession(), API_ID, 'API_HASH') as client:
    print(client.session.save())
```

4. Создай файл `~/.craft-podcast-telegram.env`:

```
TELEGRAM_API_ID=12345678
TELEGRAM_API_HASH=abcdef1234567890
TELEGRAM_SESSION_STRING=1BVtsOH...длинная строка...
```

После проверки получателя и подписи выполни команду с числовым ID своего чата.

```bash
python3 telegram-sender.py podcast.mp3 "$CHAT_ID" "Название выпуска и ссылка на источник"
```
