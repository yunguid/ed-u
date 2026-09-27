"""Support for tests/test_render_*.py: the `slow` marker and a helper that builds scene dirs from fixtures.

tests/conftest.py loads this as a plugin (`pytest_plugins`), which registers the `slow` marker (real manim
renders, several seconds each) before any test module is imported. Skip those tests with `-m "not slow"`.
"""

import json
import subprocess
import wave
from pathlib import Path

import numpy as np

FIXTURES = Path(__file__).parent / "fixtures" / "render"
LEAD_SILENCE = 0.3


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: real manim renders (several seconds each)")


def make_wav(path: Path, seconds: float, freq: int) -> None:
    """48 kHz mono s16 wav: LEAD_SILENCE of silence, then a sine tone, `seconds` long in total."""
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=mono:d={LEAD_SILENCE}",
         "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={seconds - LEAD_SILENCE}",
         "-filter_complex", "[0][1]concat=n=2:v=0:a=1", "-ac", "1", "-c:a", "pcm_s16le", str(path)],
        check=True,
    )


def make_sentence_wav(path: Path, seconds: float, starts: list[float], freq: int) -> None:
    """48 kHz mono s16 wav, `seconds` long: silent except a tone from each sentence start until 0.1 s before the
    next start (or the end), so every sentence's first sound is exactly at its start."""
    rate = 48000
    samples = np.zeros(round(seconds * rate), dtype=np.int16)
    for a, b in zip(starts, [*starts[1:], seconds]):
        i, j = round(a * rate), round((b - 0.1) * rate)
        samples[i:j] = (8000 * np.sin(2 * np.pi * freq * np.arange(1, j - i + 1) / rate)).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(samples.tobytes())


def make_scene_dir(root: Path, fixture: str, beats: list[tuple[str, float]], replace: dict | None = None,
                   sentences: dict[str, list[float]] | None = None) -> Path:
    """root/<stem>/ with scene.py from the fixture and beats.json; the wavs go to root/audio/<stem>/, outside the
    scene dir and named by a path relative to it, as the pipeline does. `replace` fills @KEY@ placeholders.
    `sentences` gives a beat's sentence start times: beats.json then lists them (as edu.narration does) and the
    beat's wav sounds from each start (make_sentence_wav) instead of after LEAD_SILENCE."""
    stem = Path(fixture).stem
    scene_dir = root / stem
    scene_dir.mkdir(parents=True)
    audio_dir = root / "audio" / stem
    audio_dir.mkdir(parents=True)
    spec = []
    for i, (beat_id, seconds) in enumerate(beats):
        wav = audio_dir / f"{beat_id}.wav"
        entry = {"id": beat_id, "audio": f"../audio/{stem}/{wav.name}", "duration": seconds}
        if sentences and beat_id in sentences:
            starts = sentences[beat_id]
            make_sentence_wav(wav, seconds, starts, 330 + 110 * i)
            entry["sentences"] = [{"start": a, "end": b - 0.1} for a, b in zip(starts, [*starts[1:], seconds])]
        else:
            make_wav(wav, seconds, 330 + 110 * i)
        spec.append(entry)
    (scene_dir / "beats.json").write_text(json.dumps({"fps": 60, "beats": spec}))
    code = (FIXTURES / fixture).read_text()
    for key, value in (replace or {}).items():
        code = code.replace(f"@{key}@", str(value))
    (scene_dir / "scene.py").write_text(code)
    return scene_dir
