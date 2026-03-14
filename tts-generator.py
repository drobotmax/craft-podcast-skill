#!/usr/bin/env python3
"""Edge TTS podcast generator – two Russian voices at 2x speed."""

import asyncio
import edge_tts
import re
import os
import sys
import tempfile
from pydub import AudioSegment

VOICES = {
    'Person1': 'ru-RU-DmitryNeural',
    'Person2': 'ru-RU-SvetlanaNeural',
}
RATE = '+100%'
SILENCE_MS = 200
BITRATE = '192k'


async def generate_segment(text, voice, output_file):
    communicate = edge_tts.Communicate(text, voice, rate=RATE)
    await communicate.save(output_file)


async def generate_podcast(script_file, output_mp3):
    with open(script_file, 'r', encoding='utf-8') as f:
        script = f.read()

    pattern = r'<(Person[12])>(.*?)</\1>'
    segments = [(m.group(1), m.group(2).strip())
                for m in re.finditer(pattern, script, re.DOTALL)
                if m.group(2).strip()]

    if not segments:
        print('ERROR: No valid segments found')
        sys.exit(1)

    print(f'Found {len(segments)} segments')

    tmpdir = tempfile.mkdtemp()
    combined = AudioSegment.empty()
    silence = AudioSegment.silent(duration=SILENCE_MS)

    for idx, (person, text) in enumerate(segments):
        tmp = os.path.join(tmpdir, f'{idx:03d}.mp3')
        voice = VOICES[person]
        try:
            await generate_segment(text, voice, tmp)
            if os.path.getsize(tmp) > 100:
                combined += AudioSegment.from_mp3(tmp) + silence
                print(f'  [{idx+1}/{len(segments)}] OK')
            else:
                print(f'  [{idx+1}/{len(segments)}] SKIP (empty)')
        except Exception as e:
            print(f'  [{idx+1}/{len(segments)}] ERROR: {e}')

    combined.export(output_mp3, format='mp3', bitrate=BITRATE)

    duration = len(combined) / 1000
    size = os.path.getsize(output_mp3)
    print(f'\nDone! {output_mp3}')
    print(f'{size / 1024 / 1024:.1f} MB, {duration / 60:.1f} min')

    # Cleanup
    import shutil
    shutil.rmtree(tmpdir)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        print('Usage: tts-generator.py <script.txt> <output.mp3>')
        sys.exit(1)
    asyncio.run(generate_podcast(sys.argv[1], sys.argv[2]))
