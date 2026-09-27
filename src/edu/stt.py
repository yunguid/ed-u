"""Local speech to text for spoken questions and dictation: ffmpeg decode -> energy gate -> mlx-whisper.

Audio never leaves the Mac and is never stored: a recording is written to a temp file only for ffmpeg, and that
file is deleted before the transcript is returned. A recording without speech never reaches Whisper, because
Whisper with a vocabulary prompt turns silence into the prompt repeated.

The model (config.STT_MODEL) stays resident on one dedicated thread, because MLX keeps its GPU streams per
thread; every transcription runs there, one at a time. `warm()` loads it ahead of the first question.
"""

import asyncio
import logging
import subprocess
import tempfile
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from edu import config

log = logging.getLogger(__name__)

SR = 16000
FRAME_S = 0.02
FLOOR_DB = -45.0  # a frame counts as voiced above max(FLOOR_DB, p10 + FLOOR_MARGIN_DB)
FLOOR_MARGIN_DB = 6.0
MIN_VOICED_S = 0.4
MIN_SPREAD_DB = 6.0  # p90 - p10 of frame energy: syllables modulate energy, a fan or hum does not
_PUNCT = "\"'()[]{}.,:;?!"
_ENDS = (".", "?", "!")

_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")
_warmup: Future | None = None


class DecodeError(ValueError):
    """ffmpeg could not read the recording."""


@dataclass(frozen=True)
class Gate:
    speech: bool
    voiced_s: float
    audio_s: float


@dataclass(frozen=True)
class Transcript:
    """The body of POST /api/transcriptions. text is "" when the gate found no speech (stt_s is then 0)."""

    text: str
    speech: bool
    voiced_s: float
    audio_s: float
    stt_s: float


def decode(path: Path) -> np.ndarray:
    """Any browser recording (webm/opus, mp4/AAC, wav) -> mono 16 kHz float32."""
    run = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
        capture_output=True,
    )
    if run.returncode != 0:
        raise DecodeError(run.stderr.decode(errors="replace").strip()[-300:] or f"ffmpeg exited {run.returncode}")
    return np.frombuffer(run.stdout, np.int16).astype(np.float32) / 32768


def speech_gate(x: np.ndarray) -> Gate:
    """Speech = at least MIN_VOICED_S of 20 ms frames above the voiced threshold AND a frame-energy spread of at
    least MIN_SPREAD_DB. Measured on the design samples: 108/108 speech clips pass, 4/4 no-speech clips fail."""
    hop = int(SR * FRAME_S)
    n = len(x) // hop
    audio_s = round(len(x) / SR, 2)
    if n == 0:
        return Gate(False, 0.0, audio_s)
    frames = x[: n * hop].reshape(n, hop)
    db = 20 * np.log10(np.sqrt(np.mean(frames**2, axis=1)) + 1e-9)
    p10, p90 = (float(v) for v in np.percentile(db, [10, 90]))
    voiced_s = float(np.sum(db > max(FLOOR_DB, p10 + FLOOR_MARGIN_DB))) * FRAME_S
    return Gate(voiced_s >= MIN_VOICED_S and p90 - p10 >= MIN_SPREAD_DB, round(voiced_s, 2), audio_s)


def lesson_prompt(plan: dict) -> str:
    """Whisper's vocabulary hint for a lesson: its title and colour-role names as whole phrases ending in a full
    stop (a prompt cut mid-word made small.en drop the question's first words).

    Whisper copies the prompt's casing, so both parts read as sentences: the title in sentence case, keeping names
    (words the colour roles or the narration capitalize mid-sentence, such as Voronoi or Bambu) and acronyms, and
    the list starting with a capital. The title as written ("Why Did the Corner Lift? First Layer and ...") turned
    a spoken question into "Why Does the Corner Lift First? Instead of the middle of the part."."""
    symbols = ", ".join(c["symbol"] for c in plan["color_roles"])
    names = {w.strip(_PUNCT) for w in symbols.split() if w[:1].isupper()}
    for beat in (b for scene in plan["scenes"] for b in scene["beats"]):
        for sentence in beat.get("sentences") or [beat["narration"]]:  # a v1 plan has one narration per beat
            words = sentence.split()
            names.update(w.strip(_PUNCT) for prev, w in zip(words, words[1:])
                         if w[:1].isupper() and not prev.endswith(_ENDS))
    words = plan["title"].split()
    title = " ".join([words[0], *(  # a word after a sentence end, a name, or an acronym (PLA, iPhone) keeps its case
        w if prev.endswith(_ENDS) or w.strip(_PUNCT) in names or w[1:] != w[1:].lower() else w.lower()
        for prev, w in zip(words, words[1:]))])
    return f"{title}. {symbols[:1].upper()}{symbols[1:]}." if symbols else f"{title}."


def _transcribe(x: np.ndarray, prompt: str | None) -> str:
    import mlx_whisper

    result = mlx_whisper.transcribe(
        x, path_or_hf_repo=config.STT_MODEL, language="en", initial_prompt=prompt,
        condition_on_previous_text=False, verbose=None,
    )
    return result["text"].strip()


async def transcribe(x: np.ndarray, prompt: str | None) -> str:
    """Transcribe 16 kHz mono audio on the STT thread."""
    return await asyncio.get_running_loop().run_in_executor(_thread, _transcribe, x, prompt)


def warm() -> None:
    """Load the model on the STT thread in the background (once per process; later calls do nothing)."""
    global _warmup
    if _warmup is None:
        _warmup = _thread.submit(_transcribe, np.zeros(SR, np.float32), None)
        _warmup.add_done_callback(_log_warmup_failure)


def _log_warmup_failure(future: Future) -> None:
    if future.exception() is not None:
        log.error("loading the speech-to-text model %s failed", config.STT_MODEL, exc_info=future.exception())


async def transcribe_recording(audio: bytes, prompt: str | None) -> Transcript:
    """Decode a browser recording, gate it and transcribe it; the audio is deleted before this returns."""
    with tempfile.NamedTemporaryFile(prefix="edu-rec-") as f:
        f.write(audio)
        f.flush()
        x = await asyncio.to_thread(decode, Path(f.name))
    gate = speech_gate(x)
    if not gate.speech:
        return Transcript("", False, gate.voiced_s, gate.audio_s, 0.0)
    started = time.monotonic()
    text = await transcribe(x, prompt)
    return Transcript(text, True, gate.voiced_s, gate.audio_s, round(time.monotonic() - started, 3))
