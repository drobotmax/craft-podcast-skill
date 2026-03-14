#!/usr/bin/env python3
"""Send audio file to Telegram group via Telethon."""

import asyncio
import os
import sys
from telethon import TelegramClient
from telethon.sessions import StringSession

ENV_FILE = os.path.expanduser('~/.craft-podcast-telegram.env')
DEFAULT_GROUP = -1234567890  # CHANGE to your Telegram group ID


def load_env(path):
    env = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if '=' in line and not line.startswith('#'):
                k, v = line.split('=', 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


async def send_audio(audio_file, group_id, caption):
    env = load_env(ENV_FILE)

    client = TelegramClient(
        StringSession(env['TELEGRAM_SESSION_STRING']),
        int(env['TELEGRAM_API_ID']),
        env['TELEGRAM_API_HASH'],
    )

    await client.connect()

    if not await client.is_user_authorized():
        print('ERROR: Not authorized')
        sys.exit(1)

    print('Connected. Sending...')
    result = await client.send_file(
        group_id,
        audio_file,
        caption=caption,
        voice=False,
    )
    print(f'Sent! Message ID: {result.id}')

    await client.disconnect()


if __name__ == '__main__':
    if len(sys.argv) < 3:
        print('Usage: telegram-sender.py <audio.mp3> <group_id> [caption]')
        sys.exit(1)

    audio = sys.argv[1]
    group = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_GROUP
    caption = sys.argv[3] if len(sys.argv) > 3 else ''

    asyncio.run(send_audio(audio, group, caption))
