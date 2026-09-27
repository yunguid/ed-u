"""Narration audio: OpenAI TTS by default, macOS `say` when EDU_TTS=say (an explicit offline choice).

Every output is normalized with ffmpeg to 48 kHz mono 16-bit PCM wav, because streamed wav headers
can carry bogus lengths. Results are cached by a hash of the provider settings and the text.
"""

import asyncio
import hashlib
import json
import logging
import os
import shutil
import tempfile
from pathlib import Path

import openai

from edu import config

CACHE_DIR = config.DATA_DIR / "tts_cache"
SILENT_ATTEMPTS = 3  # the OpenAI voice occasionally returns a silent take; ask again before failing

log = logging.getLogger(__name__)


class TTSError(Exception):
    """Narration could not be synthesized."""


async def _exec(*cmd: str) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        tail = "\n".join(err.decode(errors="replace").strip().splitlines()[-10:])
        raise TTSError(f"{Path(cmd[0]).name} exited {proc.returncode}: {tail}")
    return out


async def duration(path: Path) -> float:
    """Container duration in seconds, read with ffprobe."""
    out = await _exec("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path))
    return float(out.decode().strip())


async def _openai_raw(text: str, raw: Path) -> None:
    try:
        client = openai.AsyncOpenAI()
    except openai.OpenAIError:
        raise TTSError("OPENAI_API_KEY is not set. Set it, or run with EDU_TTS=say for offline narration.") from None
    try:
        async with client.audio.speech.with_streaming_response.create(
            model=config.TTS_MODEL,
            voice=config.TTS_VOICE,
            input=text,
            instructions=config.TTS_INSTRUCTIONS,
            response_format="wav",
        ) as response:
            await response.stream_to_file(raw)
    except openai.AuthenticationError:
        raise TTSError(
            "OpenAI rejected OPENAI_API_KEY (401). Set a valid key, or run with EDU_TTS=say for offline narration."
        ) from None
    finally:
        await client.close()


async def _say_raw(text: str, raw: Path) -> None:
    text_file = raw.with_suffix(".txt")
    text_file.write_text(text)
    await _exec("say", "-r", str(config.TTS_SAY_RATE), "-o", str(raw), "-f", str(text_file))


def _cache_key(text: str) -> tuple[str, str]:
    if config.TTS_PROVIDER == "openai":
        settings = ["openai", config.TTS_MODEL, config.TTS_VOICE, config.TTS_INSTRUCTIONS, text]
        suffix = ".wav"
    elif config.TTS_PROVIDER == "say":
        settings = ["say", config.TTS_SAY_RATE, text]
        suffix = ".aiff"
    else:
        raise TTSError(f"EDU_TTS must be 'openai' or 'say', got {config.TTS_PROVIDER!r}")
    return hashlib.sha256(json.dumps(settings).encode()).hexdigest()[:32], suffix


async def synthesize(text: str, out_wav: Path) -> float:
    """Write `text` as narration to `out_wav` (48 kHz mono s16 wav) and return its duration in seconds."""
    if not text.strip():
        raise TTSError("cannot synthesize empty narration")
    key, raw_suffix = _cache_key(text)
    cached = CACHE_DIR / f"{key}.wav"
    if not cached.exists():
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        from edu import narration  # narration imports this module

        with tempfile.TemporaryDirectory(dir=CACHE_DIR) as tmp:
            raw = Path(tmp) / f"raw{raw_suffix}"
            normalized = Path(tmp) / "out.wav"
            for attempt in range(1, SILENT_ATTEMPTS + 1):
                if config.TTS_PROVIDER == "openai":
                    await _openai_raw(text, raw)
                else:
                    await _say_raw(text, raw)
                await _exec(
                    "ffmpeg", "-v", "error", "-y", "-i", str(raw),
                    "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", "-map_metadata", "-1", str(normalized),
                )
                try:
                    narration.trim(narration._read(normalized))
                    break
                except TTSError:
                    log.warning("take %d of %r came back silent", attempt, text)
            else:
                raise TTSError(f"the synthesized sentence is silent in {SILENT_ATTEMPTS} takes: {text!r}")
            os.replace(normalized, cached)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    partial = out_wav.with_name(out_wav.name + ".partial")
    shutil.copyfile(cached, partial)
    os.replace(partial, out_wav)
    return await duration(out_wav)
