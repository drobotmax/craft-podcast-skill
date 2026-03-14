---
name: craft-podcast
description: >
  YouTube video → Russian podcast summary → TTS audio → Telegram.
  Triggers: craft podcast, создать подкаст, подкаст из видео, youtube podcast,
  craft-podcast, podcast summary, саммари видео.
---

# Craft Podcast Generator

YouTube URL → исследование → русский подкаст-диалог → Edge TTS 2x → Telegram "Craft Podcasts"

## Quick Start

Пользователь даёт YouTube URL. Скилл выдаёт: MP3 подкаст в Telegram + сохранённый транскрипт.

**ВАЖНО: Полностью автоматический режим. Никаких вопросов, подтверждений или пауз.
Получил URL → Extract → Research → Script → TTS → Telegram. Без остановок.**

## Process

### Phase 1: Extract (без браузера)

**Step 1: Получить video ID**

Парсим из URL (поддержка форматов):
- `youtube.com/watch?v=VIDEO_ID`
- `youtu.be/VIDEO_ID`
- `youtube.com/embed/VIDEO_ID`

```python
import re
def extract_video_id(url):
    patterns = [
        r'(?:v=|youtu\.be/|embed/)([a-zA-Z0-9_-]{11})',
    ]
    for p in patterns:
        m = re.search(p, url)
        if m:
            return m.group(1)
    return None
```

**Step 2: Достать субтитры**

```python
from youtube_transcript_api import YouTubeTranscriptApi

try:
    transcript = YouTubeTranscriptApi.get_transcript(video_id, languages=['ru', 'en'])
    text = ' '.join([t['text'] for t in transcript])
except:
    # Попробовать список доступных
    try:
        tl = YouTubeTranscriptApi.list_transcripts(video_id)
        for t in tl:
            transcript = t.fetch()
            text = ' '.join([t['text'] for t in transcript])
            break
    except:
        text = None  # Нет субтитров – используем research
```

**Step 3: Метаданные видео**

WebFetch на `https://noembed.com/embed?url=https://www.youtube.com/watch?v={video_id}` → title, author_name.

Если noembed не работает → WebSearch `"{video_title}" site:youtube.com`.

**Playwright ТОЛЬКО если** и transcript API, и noembed не сработали.
В этом случае: `pkill -f "Google Chrome"` → sleep 2 → Playwright MCP navigate.

### Phase 2: Research

Параллельные WebSearch запросы:
- Каждый спикер/гость: `"[Name] background career"`
- Тема видео: `"[Topic] key insights summary"`
- Podcast notes: `"[Video title] podcast notes summary"`

WebFetch для детальных заметок с найденных страниц (podcastnotes.org, etc.).

### Phase 3: Script

Написать русский диалог на основе транскрипта + исследования:

**Формат:**
```
<Person1>Текст ведущего</Person1>
<Person2>Текст эксперта</Person2>
```

**Правила сценария:**
- Person1: мужской ведущий (энергичный, любопытный)
- Person2: женский эксперт (аналитичный, глубокий)
- 35–45 реплик
- Язык: русский
- Структура: Приветствие → Кто герои → Ключевые инсайты → Обсуждение → Заключение
- Конкретика: цифры, факты, протоколы из видео
- Без длинного тире (—), только короткое (–)

**Сохранить транскрипт:**
`/Users/drobotmaxim/MaxOS/data/transcripts/transcript_[slug].txt`

### Phase 4: Generate & Send

**Step 1: Генерация аудио**

Запустить скрипт из `references/tts-generator.py`:
```bash
python3.11 ~/.claude/skills/craft-podcast/references/tts-generator.py \
  /Users/drobotmaxim/MaxOS/data/transcripts/transcript_[slug].txt \
  /Users/drobotmaxim/MaxOS/data/audio/podcast_[slug].mp3
```

Или inline Python – см. шаблон в `references/tts-generator.py`.

**Step 2: Отправка в Telegram**

Подготовить caption:
```
🎙 [Название видео]

[2–3 предложения с ключевыми инсайтами]

[YouTube URL]
```

Отправлять сразу, без подтверждения:
```bash
pkill -f "telegram-mcp"
sleep 2
python3.11 ~/.claude/skills/craft-podcast/references/telegram-sender.py \
  /Users/drobotmaxim/MaxOS/data/audio/podcast_[slug].mp3 \
  -5125903057 \
  "caption text"
```

## Error Handling

| Ошибка | Решение |
|--------|---------|
| Нет субтитров | Fallback на описание + WebSearch research |
| Chrome занят | `pkill -f "Google Chrome"` → sleep 2 |
| Telegram session conflict | `pkill -f "telegram-mcp"` → sleep 2 |
| Edge TTS пустой сегмент | Пропустить (size < 100 bytes) |
| Длинный текст в сегменте | Разбить по предложениям |

## Dependencies

```bash
pip3.11 install edge-tts pydub telethon youtube-transcript-api
```

Также нужен `ffmpeg` (для pydub).

## Output

```
~/MaxOS/data/
├── audio/podcast_[slug].mp3          # MP3, 192kbps, ~3-5 min
└── transcripts/transcript_[slug].txt  # Сценарий с Person1/Person2
```

## Rules

- **ZERO подтверждений.** Весь пайплайн автоматический от URL до Telegram. Не спрашивать, не показывать черновики, не ждать одобрения.
- Не использовать TodoWrite, AskUserQuestion, EnterPlanMode – просто делать.
- Отправлять в Telegram сразу, без подтверждения
- НИКОГДА не использовать длинное тире (—) – только короткое (–)
- Русский для контента, английский для имён файлов
- Максимум 3 попытки генерации сценария если формат невалидный
- Валидация regex: `r'<(Person[12])>(.*?)</\1>'` – должен найти 30+ совпадений
