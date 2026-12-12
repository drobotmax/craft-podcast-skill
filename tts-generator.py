#!/usr/bin/env python3
"""Gemini Multi-Speaker TTS podcast generator via OpenRouter API."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

API_URL = 'https://openrouter.ai/api/v1/audio/speech'
DEFAULT_MODEL = 'google/gemini-3.8-flash-tts'
DEFAULT_ENV_FILE = Path.home() / '.craft-podcast.env'
DEFAULT_VOICES = {
    'Person1': 'Puck',
    'Person2': 'Kore',
}
DEFAULT_INSTRUCTIONS = (
    'Естественный живой русскоязычный подкаст в духе двух равноправных соведущих. '
    'Разговорная интонация, лёгкая динамика, естественный подхват мысли собеседника, '
    'без дикторской монотонности и искусственных пауз.'
)
BITRATE = '192k'
SAMPLE_RATE = 24000
CHUNK_GAP_MS = 180
MAX_CHUNK_CHARS = 2200
MAX_CHUNK_TURNS = 8
REQUEST_TIMEOUT_S = 180
REQUEST_GAP_S = 1.0


class SynthesisFailure(RuntimeError):
    """Safe diagnostic context without source text or API credentials."""

    def __init__(self, chunk_idx, cause):
        self.chunk_idx = chunk_idx
        self.cause = cause
        super().__init__(cause)

    def __str__(self):
        return f'chunk={self.chunk_idx}, cause={self.cause}'


def load_api_key(env_file: Path) -> str:
    val = os.environ.get('OPENROUTER_API_KEY', '').strip()
    if val:
        return val
    if env_file.is_file():
        for line in env_file.read_text(encoding='utf-8').splitlines():
            s = line.strip()
            if s.startswith('OPENROUTER_API_KEY='):
                raw = s.split('=', 1)[1].strip()
                if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
                    raw = raw[1:-1]
                if raw:
                    return raw
    raise ValueError('OPENROUTER_API_KEY not found in environment or env file')


def parse_script(script_text: str):
    pattern = r'<(Person[12])>(.*?)</\1>'
    segments = [
        (m.group(1), m.group(2).strip())
        for m in re.finditer(pattern, script_text, re.DOTALL)
    ]
    if any(not text or re.search(r'</?Person[12]>', text) for _, text in segments):
        raise ValueError('Empty turn or nested speaker tags')
    if re.sub(pattern, '', script_text, flags=re.DOTALL).strip():
        raise ValueError('Unexpected text or malformed speaker tags')
    if not segments:
        raise ValueError('No valid segments found')
    return segments


def group_into_chunks(segments, max_chars: int, max_turns: int):
    """Group consecutive turns into multi-speaker chunks within safe size limits."""
    expanded = []
    for person, text in segments:
        if len(text) <= max_chars:
            expanded.append((person, text))
        else:
            parts = textwrap.wrap(
                text,
                width=max_chars,
                break_long_words=False,
                break_on_hyphens=False,
            )
            for part in parts:
                expanded.append((person, part))

    chunks = []
    current = []
    current_chars = 0
    for person, text in expanded:
        would_exceed = (
            current
            and (len(current) >= max_turns or current_chars + len(text) > max_chars)
        )
        if would_exceed:
            chunks.append(current)
            current = []
            current_chars = 0
        current.append((person, text))
        current_chars += len(text)
    if current:
        chunks.append(current)
    return chunks


def wav_duration_seconds(path: Path) -> float:
    with wave.open(str(path), 'rb') as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        if frames <= 0 or rate <= 0:
            return 0.0
        return frames / float(rate)


def normalize_to_wav(raw_bytes: bytes, out_wav: Path, tmp_dir: Path):
    """Ensure every synthesized chunk is a uniform 24 kHz mono 16-bit PCM WAV."""
    if len(raw_bytes) <= 100:
        raise RuntimeError('Empty audio payload')
    raw_in = tmp_dir / f'{out_wav.stem}.raw'
    raw_in.write_bytes(raw_bytes)
    if raw_bytes[:4] == b'RIFF':
        cmd = [
            'ffmpeg', '-nostdin', '-v', 'error', '-y',
            '-i', str(raw_in),
            '-ar', str(SAMPLE_RATE), '-ac', '1', '-c:a', 'pcm_s16le',
            str(out_wav),
        ]
    else:
        cmd = [
            'ffmpeg', '-nostdin', '-v', 'error', '-y',
            '-f', 's16le', '-ar', str(SAMPLE_RATE), '-ac', '1',
            '-i', str(raw_in),
            '-c:a', 'pcm_s16le',
            str(out_wav),
        ]
    subprocess.run(cmd, check=True)
    raw_in.unlink(missing_ok=True)
    if wav_duration_seconds(out_wav) <= 0.0:
        raise RuntimeError('Zero-duration WAV chunk')


def synthesize_chunk(
    chunk_turns,
    voices: dict,
    model: str,
    instructions: str,
    api_key: str,
    out_wav: Path,
    tmp_dir: Path,
    chunk_idx: int,
):
    payload = {
        'model': model,
        'instructions': instructions,
        'input': [
            {'voice': voices[person], 'text': text}
            for person, text in chunk_turns
        ],
        'response_format': 'wav',
    }
    body_bytes = json.dumps(payload, ensure_ascii=False).encode('utf-8')

    for attempt in range(3):
        req = urllib.request.Request(
            API_URL,
            data=body_bytes,
            headers={
                'Authorization': f'Bearer {api_key}',
                'Content-Type': 'application/json',
                'X-Title': 'Craft Podcast',
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
                data = resp.read()
            normalize_to_wav(data, out_wav, tmp_dir)
            return
        except urllib.error.HTTPError as exc:
            cause = f'HTTP {exc.code}'
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise SynthesisFailure(chunk_idx, cause) from None
            retry_after = (exc.headers or {}).get('Retry-After', '')
            delay = 5 * (attempt + 1) ** 2
            if retry_after.isdigit():
                if int(retry_after) > 60:
                    raise SynthesisFailure(chunk_idx, cause + '; retry later') from None
                delay = max(delay, int(retry_after))
            print(f'[retry] chunk={chunk_idx}, {cause}; waiting {delay}s',
                  file=sys.stderr, flush=True)
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
            if attempt == 2:
                raise SynthesisFailure(chunk_idx, type(exc).__name__) from None
            delay = 3 * (attempt + 1)
            print(f'[retry] chunk={chunk_idx}, {type(exc).__name__}; waiting {delay}s',
                  file=sys.stderr, flush=True)
            time.sleep(delay)


def make_silence_wav(path: Path, duration_ms: int):
    num_frames = int(SAMPLE_RATE * duration_ms / 1000)
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(b'\x00\x00' * num_frames)


def generate_podcast(
    script_file: str,
    output_mp3: str,
    model: str,
    voices: dict,
    instructions: str,
    env_file: Path,
    cache_dir: str | None = None,
    max_chunk_chars: int = MAX_CHUNK_CHARS,
    max_chunk_turns: int = MAX_CHUNK_TURNS,
):
    script_text = Path(script_file).read_text(encoding='utf-8')
    segments = parse_script(script_text)
    chunks = group_into_chunks(segments, max_chunk_chars, max_chunk_turns)
    print(f'Found {len(segments)} turns -> {len(chunks)} dialogue chunk(s)')

    output_path = Path(output_mp3)
    if output_path.exists():
        raise FileExistsError(f'Output already exists: {output_path}')
    if not output_path.parent.is_dir():
        raise FileNotFoundError(f'Output directory does not exist: {output_path.parent}')

    api_key = None
    cache = Path(cache_dir) if cache_dir else None
    if cache:
        cache.mkdir(parents=True, exist_ok=True)

    requests_started = False
    total_duration = 0.0
    with tempfile.TemporaryDirectory(dir=output_path.parent) as tmpdir_str:
        tmpdir = Path(tmpdir_str)
        chunk_wavs = []
        for idx, chunk_turns in enumerate(chunks, start=1):
            wav_path = tmpdir / f'chunk_{idx:03d}.wav'
            cache_key = hashlib.sha256(json.dumps({
                'turns': [[p, t] for p, t in chunk_turns],
                'voices': voices,
                'model': model,
                'instructions': instructions,
                'sample_rate': SAMPLE_RATE,
                'version': 2,
            }, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
            cached = cache / f'{cache_key}.wav' if cache else None
            cache_hit = False

            if cached and cached.is_file():
                try:
                    if wav_duration_seconds(cached) > 0.0:
                        shutil.copyfile(cached, wav_path)
                        cache_hit = True
                except Exception:
                    pass  # Regenerate invalid cache entries atomically.

            if not cache_hit:
                if api_key is None:
                    api_key = load_api_key(env_file)
                if requests_started:
                    time.sleep(REQUEST_GAP_S)
                requests_started = True
                synthesize_chunk(
                    chunk_turns=chunk_turns,
                    voices=voices,
                    model=model,
                    instructions=instructions,
                    api_key=api_key,
                    out_wav=wav_path,
                    tmp_dir=tmpdir,
                    chunk_idx=idx,
                )
                if cached:
                    with tempfile.NamedTemporaryFile(dir=cache, suffix='.partial', delete=False) as staged:
                        staged_path = Path(staged.name)
                    try:
                        shutil.copyfile(wav_path, staged_path)
                        os.replace(staged_path, cached)
                    finally:
                        staged_path.unlink(missing_ok=True)

            dur = wav_duration_seconds(wav_path)
            if dur <= 0.0:
                raise RuntimeError(f'Zero-duration audio chunk: {idx}')
            chunk_wavs.append(wav_path)
            total_duration += dur
            print(f'  [{idx}/{len(chunks)}] OK ({dur:.1f}s)' + (' (cache)' if cache_hit else ''))

        concat_list = tmpdir / 'concat.txt'
        gap_wav = tmpdir / 'gap.wav'
        make_silence_wav(gap_wav, CHUNK_GAP_MS)
        lines = []
        for i, w in enumerate(chunk_wavs):
            if i > 0:
                lines.append(f"file '{gap_wav.name}'")
            lines.append(f"file '{w.name}'")
        concat_list.write_text('\n'.join(lines) + '\n', encoding='utf-8')

        staged_mp3 = tmpdir / 'podcast.mp3'
        subprocess.run(
            [
                'ffmpeg', '-nostdin', '-v', 'error', '-y',
                '-f', 'concat', '-safe', '0', '-i', str(concat_list),
                '-c:a', 'libmp3lame', '-b:a', BITRATE, '-ar', str(SAMPLE_RATE), '-ac', '1',
                str(staged_mp3),
            ],
            check=True,
        )

        # Exclusive creation preserves any output another process just created.
        try:
            target = output_path.open('xb')
        except FileExistsError:
            raise FileExistsError(f'Output already exists: {output_path}') from None
        try:
            with target, staged_mp3.open('rb') as source:
                shutil.copyfileobj(source, target)
        except BaseException:
            output_path.unlink(missing_ok=True)
            raise

    total_duration += max(0, len(chunk_wavs) - 1) * CHUNK_GAP_MS / 1000.0
    size = output_path.stat().st_size
    print(f'\nDone! {output_path}')
    print(f'{size / 1024 / 1024:.2f} MB, {total_duration / 60:.1f} min ({total_duration:.1f}s)')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('script', help='UTF-8 dialogue with Person1/Person2 tags')
    parser.add_argument('output', help='New MP3 path; existing files are preserved')
    parser.add_argument('--model', default=DEFAULT_MODEL, help=f'OpenRouter TTS model (default: {DEFAULT_MODEL})')
    parser.add_argument('--voice1', default=DEFAULT_VOICES['Person1'], help='Gemini voice for Person1 (default: Puck)')
    parser.add_argument('--voice2', default=DEFAULT_VOICES['Person2'], help='Gemini voice for Person2 (default: Kore)')
    parser.add_argument('--instructions', default=DEFAULT_INSTRUCTIONS, help='Style instructions for Gemini TTS')
    parser.add_argument('--env-file', default=str(DEFAULT_ENV_FILE), help='Dotenv file with OPENROUTER_API_KEY')
    parser.add_argument('--cache-dir', help='Private task directory for resumable completed chunks')
    parser.add_argument('--max-chunk-chars', type=int, default=MAX_CHUNK_CHARS)
    parser.add_argument('--max-chunk-turns', type=int, default=MAX_CHUNK_TURNS)
    args = parser.parse_args()

    voices = {'Person1': args.voice1, 'Person2': args.voice2}
    try:
        generate_podcast(
            script_file=args.script,
            output_mp3=args.output,
            model=args.model,
            voices=voices,
            instructions=args.instructions,
            env_file=Path(args.env_file),
            cache_dir=args.cache_dir,
            max_chunk_chars=args.max_chunk_chars,
            max_chunk_turns=args.max_chunk_turns,
        )
        return 0
    except Exception as exc:
        detail = str(exc) if isinstance(exc, (SynthesisFailure, ValueError, FileExistsError, FileNotFoundError)) else type(exc).__name__
        print(f'ERROR: {detail}; no finished podcast was published.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
