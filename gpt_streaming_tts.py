#!/usr/bin/env python3
"""GPT-4o streaming TTS demo for Sinhala banking prompts.

Streams audio from OpenAI's GPT-4o-mini-tts model using asyncio and writes the
result to disk while optionally playing it back via the system audio device.
The script mirrors the instructions/tone used by the Sinhala banking assistant
so it can be dropped into a backend service.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Tuple

from dotenv import load_dotenv
from openai import AsyncOpenAI

# Load environment variables so we reuse the same credentials as the app.
load_dotenv(dotenv_path=Path(__file__).with_name('.env'))

# Sample Sinhala script (same as the one used in the backend flows).
INPUT_TEXT = """ආයුබෝවන්! ලංකා කොමර්ෂල් බැංකුව වෙත ඔබව සාදරයෙන් පිළිගනිමු.
අපගේ අරමුණ ඔබගේ සියලුම බැංකු අවශ්‍යතා සඳහා විශ්වසදායක සහයකරුවා වීමයි.

අප සතු ණය පහසුකම් මගින් ඔබට ඔබේ සිහින සැබෑ කරගැනීමට අවස්ථාව සපයනු ලැබේ.
නිවාස ණය, ව්‍යාපාරික ණය, වාහන ණය සහ පුද්ගලික ණය පහසුකම් ඔබට අවශ්‍යය තත්වයට ගැළපෙන ආකාරයෙන් ලබා ගත හැක.

අඩු පොලී අනුපාත, පහසු ගෙවීම් ක්‍රම අපගේ විශේෂත්වයයි.
ඔබට අදම අප සමඟ කතාබස් කර ඔබට ගැළපෙන ණය පිළිබඳ වැඩි විස්තර ලබාගත හැක.

ලංකා කොමර්ෂල් බැංකුව — ඔබගේ විශ්වාසනීය මිතුරා."""

DEFAULT_INSTRUCTIONS = (
    "Voice: Warm, empathetic Sinhala banking advisor. Read every word from the "
    "customer-facing script with a calm, confident tone. Use complete sentences, "
    "gentle emphasis on key figures, and a moderate pace so every detail is audible."
)


def has_sinhala(text: str) -> bool:
    """Return True if any Sinhala characters are present."""
    return any(0x0D80 <= ord(char) <= 0x0DFF for char in text)


def add_phonetic_hints(text: str) -> str:
    """Add lightweight phonetic cues to tricky Sinhala banking terms."""
    replacements = {
        'ආයුබෝවන්': 'ආයුබෝවන් (ah-yu-bo-wan)',
        'සම්පත්': 'සම්පත් (sam-path)',
        'බැංකුව': 'බැංකුව (bank-u-wa)',
        'ගිණුම': 'ගිණුම (gi-nu-ma)',
        'ශේෂය': 'ශේෂය (she-sha-ya)',
        'ස්තූතියි': 'ස්තූතියි (stu-ti-yi)',
    }
    enhanced = text
    for original, replacement in replacements.items():
        if original in enhanced:
            enhanced = enhanced.replace(original, replacement)
    return enhanced


async def synthesize_gpt_tts(text: str) -> Tuple[bytes, str]:
    """Generate TTS audio bytes using GPT-4o streaming."""
    api_key = os.getenv('OPENAI_API_KEY')
    if not api_key:
        raise RuntimeError('OPENAI_API_KEY is missing. Check your .env file.')

    model = os.getenv('GPT_TTS_MODEL', 'gpt-4o-mini-tts')
    voice = os.getenv('GPT_TTS_VOICE', 'alloy')
    speed = float(os.getenv('GPT_TTS_SPEED', '1.0'))
    response_format = os.getenv('GPT_TTS_FORMAT', 'mp3')

    instructions = os.getenv('GPT_TTS_INSTRUCTIONS', DEFAULT_INSTRUCTIONS).strip()
    if has_sinhala(text):
        text = add_phonetic_hints(text)
        instructions += " Emphasize Sinhala vowel clarity with an energetic, confident banking tone."

    client = AsyncOpenAI(api_key=api_key)

    async with client.audio.speech.with_streaming_response.create(
        model=model,
        voice=voice,
        input=text,
        instructions=instructions,
        response_format=response_format,
        speed=speed,
    ) as response:
        chunks = [chunk async for chunk in response.aiter_bytes()]

    audio_bytes = b"".join(chunks)
    return audio_bytes, response_format


async def play_local(audio_bytes: bytes, file_suffix: str) -> None:
    """Fire-and-forget playback using the macOS `afplay` utility."""
    import tempfile
    import subprocess

    suffix = f'.{file_suffix}'
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp.flush()
        file_path = Path(tmp.name)

    try:
        subprocess.run(['afplay', str(file_path)], check=True)
    finally:
        file_path.unlink(missing_ok=True)


async def main() -> None:
    print('🎙️ GPT-4o Streaming TTS Demo (Sinhala Banking)')
    audio_bytes, fmt = await synthesize_gpt_tts(INPUT_TEXT)

    output_path = Path(f'gpt_4o_sample.{fmt}')
    output_path.write_bytes(audio_bytes)

    print(f'✅ Synthesized audio saved to {output_path.resolve()}')
    print(f'   Voice : {os.getenv("GPT_TTS_VOICE", "alloy")}')
    print(f'   Model : {os.getenv("GPT_TTS_MODEL", "gpt-4o-mini-tts")}')
    print(f'   Format: {fmt} | Speed: {os.getenv("GPT_TTS_SPEED", "1.0")}x')

    try:
        await play_local(audio_bytes, fmt)
        print('🔊 Playback complete (afplay).')
    except Exception as exc:
        print(f'⚠️ Playback skipped: {exc}')


if __name__ == '__main__':
    asyncio.run(main())
