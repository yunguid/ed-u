"""Narration built one sentence at a time.

Each sentence is synthesized on its own (edu.tts caches it by text), its edge silence is trimmed, and a beat's
sentences are joined with fixed pauses into the beat's wav. Because every sentence's place in that wav is known to
the sample, captions show one sentence at a time with exact cues, and EdScene.sentence(n) can start an animation on
the sentence's first word.

Pacing: if the voice speaks faster than MAX_SPEECH_WPM over the whole lesson (words over trimmed speech time), every
sentence is slowed by one common factor with ffmpeg's pitch-preserving atempo, never below MIN_TEMPO.
"""

import asyncio
import logging
import math
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from edu import tts

log = logging.getLogger(__name__)

RATE = 48000
SENTENCE_PAUSE_S = 0.35  # silence after each sentence of a beat but the last
BEAT_PAUSE_S = 0.6  # silence after a beat's last sentence, before the next beat's first word
MAX_SPEECH_WPM = 165.0
MIN_TEMPO = 0.8
EDGE_DB = -45.0  # a 10 ms window louder than this counts as speech
EDGE_MARGIN_S = 0.03  # kept on both sides of the detected speech, so soft onsets and tails are not clipped
TTS_PARALLEL = 6
MIN_PAUSE_S = 0.12  # an internal silence at least this long can precede a caption cue (edu.render.media)


def _read(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
            raise tts.TTSError(f"{path} is not 48 kHz mono 16-bit")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def _write(path: Path, samples: np.ndarray, channels: int = 1) -> None:
    """16-bit wav at RATE; with channels=2 every sample goes to both channels."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    with wave.open(str(partial), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.repeat(samples.astype(np.int16), channels).tobytes())
    os.replace(partial, path)


def trim(samples: np.ndarray) -> np.ndarray:
    """The samples from EDGE_MARGIN_S before the first speech window to EDGE_MARGIN_S after the last one."""
    win = RATE // 100
    n = len(samples) // win
    if n == 0:
        raise tts.TTSError("the synthesized sentence is shorter than 10 ms")
    frames = samples[: n * win].astype(np.float64).reshape(n, win) / 32768
    db = 20 * np.log10(np.sqrt((frames**2).mean(axis=1)) + 1e-9)
    loud = np.flatnonzero(db > EDGE_DB)
    if len(loud) == 0:
        raise tts.TTSError("the synthesized sentence is silent")
    margin = int(EDGE_MARGIN_S * RATE)
    return samples[max(loud[0] * win - margin, 0) : min((loud[-1] + 1) * win + margin, len(samples))]


def pauses(beat_wav: Path, start: float, end: float) -> list[tuple[float, float]]:
    """(start, end) seconds, from the start of the beat's wav, of every silence of MIN_PAUSE_S or more inside
    [start, end] with speech on both sides; a 10 ms window at or below EDGE_DB is silent, as in trim()."""
    with wave.open(str(beat_wav)) as w:
        channels = w.getnchannels()
        if (w.getframerate(), w.getsampwidth()) != (RATE, 2):
            raise tts.TTSError(f"{beat_wav} is not 48 kHz 16-bit")
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)[::channels]
    win = RATE // 100
    first, last = math.ceil(start * 100), math.floor(end * 100)
    frames = samples[first * win : last * win].astype(np.float64)
    frames = frames[: len(frames) // win * win].reshape(-1, win) / 32768
    silent = 20 * np.log10(np.sqrt((frames**2).mean(axis=1)) + 1e-9) <= EDGE_DB
    found, run = [], 0
    for i, quiet in enumerate(silent):
        if quiet:
            run += 1
            continue
        if run * win >= MIN_PAUSE_S * RATE and run < i:  # a run that starts at the span's edge is the trim margin
            found.append(((first + i - run) / 100, (first + i) / 100))
        run = 0
    return found


def _stretch(samples: np.ndarray, tempo: float) -> np.ndarray:
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / "in.wav", Path(tmp) / "out.wav"
        _write(src, samples)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter:a", f"atempo={tempo:.4f}",
             "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le", str(dst)],
            check=True, stdin=subprocess.DEVNULL, capture_output=True,
        )
        return _read(dst)


def _number_words(n: int) -> int:
    """How many words English uses to say the integer n."""
    if n < 20:
        return 1
    if n < 100:
        return 1 + (n % 10 > 0)
    if n < 1000:
        return 2 + (_number_words(n % 100) if n % 100 else 0)
    size = next(s for s in (10**12, 10**9, 10**6, 10**3) if n >= s)
    return _number_words(n // size) + 1 + (_number_words(n % size) if n % size else 0)


def words(text: str) -> int:
    """Spoken words in a narration sentence: "$130 million" is five ("one hundred thirty million dollars"), "1989"
    two, "140°C" five, "3x" two. Counting whitespace tokens instead undercounts number-heavy narration by 5-8%."""
    count = 0
    for token in text.split():
        number = re.search(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?", token)
        if not number:
            count += 1
            continue
        whole = int(number[0].split(".")[0].replace(",", ""))
        year = re.fullmatch(r"(1[89]|20)\d\d", number[0]) and "$" not in token
        count += 2 if year else _number_words(whole) + (1 + len(number[1]) if number[1] else 0)
        count += ("$" in token) + ("%" in token) + 2 * ("°" in token)
        rest = token[number.end():].strip(".,;:?!")
        count += rest in ("x", "X") or (bool(rest) and rest not in ("s", "°C", "°F", "%"))
    return count


async def narrate(beats: list[tuple[str, list[str]]], audio_dir: Path) -> tuple[dict[str, dict], dict]:
    """Write audio_dir/<beat_id>.wav (stereo) for every (beat_id, sentences) and return ({beat_id: {"duration",
    "sentences": [{"start", "end", "text"}]}}, pacing stats). Offsets are seconds from the start of the beat's wav;
    "end" is where the sentence's speech stops, before its pause."""
    if not beats:
        return {}, {
            "words": 0,
            "voice_wpm": 0.0,
            "tempo": 1.0,
            "speech_wpm": 0.0,
            "narration_wpm": 0.0,
            "narration_s": 0.0,
        }
    slots = asyncio.Semaphore(TTS_PARALLEL)

    async def one(beat_id: str, k: int, text: str) -> np.ndarray:
        async with slots:
            raw = audio_dir / "sentences" / f"{beat_id}_{k}.wav"
            await tts.synthesize(text, raw)
        return trim(_read(raw))

    clips = await asyncio.gather(*(one(b, k, s) for b, sentences in beats for k, s in enumerate(sentences, 1)))
    total_words = sum(words(s) for _, sentences in beats for s in sentences)
    speech_s = sum(len(c) for c in clips) / RATE
    raw_wpm = (60 * total_words / speech_s) if speech_s > 0 else 0.0
    tempo = min(1.0, MAX_SPEECH_WPM / raw_wpm) if raw_wpm > 0 else 1.0
    if tempo < MIN_TEMPO:
        log.error("the voice speaks %.0f wpm; slowing it to %.0f%% only reaches %.0f wpm (target %.0f)",
                  raw_wpm, 100 * MIN_TEMPO, raw_wpm * MIN_TEMPO, MAX_SPEECH_WPM)
        tempo = MIN_TEMPO
    if tempo < 1.0:
        clips = await asyncio.gather(*(asyncio.to_thread(_stretch, c, tempo) for c in clips))

    out, i = {}, 0
    sentence_gap = np.zeros(round(SENTENCE_PAUSE_S * RATE), dtype=np.int16)
    beat_gap = np.zeros(round(BEAT_PAUSE_S * RATE), dtype=np.int16)
    for beat_id, sentences in beats:
        parts, cues, at = [], [], 0
        for k, text in enumerate(sentences):
            clip = clips[i]
            i += 1
            cues.append({"start": at / RATE, "end": (at + len(clip)) / RATE, "text": text})
            gap = sentence_gap if k + 1 < len(sentences) else beat_gap
            parts += [clip, gap]
            at += len(clip) + len(gap)
        # stereo: manim encodes the scene's audio as stereo AAC, and upmixing a mono track there (swresample's
        # default) would play the narration 3 dB quieter than it was synthesized
        combined = np.concatenate(parts) if parts else np.zeros(0, dtype=np.int16)
        _write(audio_dir / f"{beat_id}.wav", combined, channels=2)
        out[beat_id] = {"duration": at / RATE, "sentences": cues}
    audio_s = sum(b["duration"] for b in out.values())
    final_speech_s = sum(len(c) for c in clips) / RATE
    stats = {
        "words": total_words,
        "voice_wpm": round(raw_wpm, 1),
        "tempo": round(tempo, 4),
        "speech_wpm": round(60 * total_words / final_speech_s, 1) if final_speech_s > 0 else 0.0,
        "narration_wpm": round(60 * total_words / audio_s, 1) if audio_s > 0 else 0.0,
        "narration_s": round(audio_s, 2),
    }
    return out, stats
