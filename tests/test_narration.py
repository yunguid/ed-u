"""edu.narration: per-sentence clips trimmed and joined with fixed pauses, one shared tempo, spoken-word counts.

tts.synthesize is replaced by a stand-in whose "voice" is a tone of a known length per word between known
silences, so every offset can be computed exactly; the tempo change runs the real ffmpeg atempo."""

import asyncio
import json
import logging
import subprocess
import wave

import numpy as np
import pytest

from edu import narration, tts
from edu.render import media, runner

RATE = narration.RATE
LEAD_S, TAIL_S = 0.2, 0.3  # silence the stand-in voice puts around each sentence (whole 10 ms windows)
MARGIN = int(narration.EDGE_MARGIN_S * RATE)


def _voice(seconds_per_word: float):
    """A tts.synthesize stand-in: LEAD_S of silence, a tone of seconds_per_word per word, TAIL_S of silence."""
    calls = []

    async def synthesize(text: str, out_wav) -> float:
        calls.append(text)
        n = round(len(text.split()) * seconds_per_word * RATE / 480) * 480
        tone = (8000 * np.sin(2 * np.pi * 440 * np.arange(n) / RATE)).astype(np.int16)
        samples = np.concatenate([np.zeros(int(LEAD_S * RATE), np.int16), tone, np.zeros(int(TAIL_S * RATE), np.int16)])
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
            w.writeframes(samples.tobytes())
        return len(samples) / RATE

    synthesize.calls = calls
    synthesize.tone_s = lambda text: round(len(text.split()) * seconds_per_word * RATE / 480) * 480 / RATE
    return synthesize


def _samples(path) -> np.ndarray:
    """A beat wav's samples: it is stereo with the same samples in both channels."""
    with wave.open(str(path)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (RATE, 2, 2)
        both = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2)
    assert (both[:, 0] == both[:, 1]).all()
    return both[:, 0]


BEATS = [("s1b1", ["Here is the pan.", "It is very hot now."]), ("s1b2", ["The steak goes in."])]


def test_sentences_are_trimmed_and_joined_with_fixed_pauses(tmp_path, monkeypatch):
    voice = _voice(0.4)  # 150 wpm: no tempo change
    monkeypatch.setattr(tts, "synthesize", voice)
    timing, stats = asyncio.run(narration.narrate(BEATS, tmp_path))
    assert voice.calls == ["Here is the pan.", "It is very hot now.", "The steak goes in."]
    assert stats["tempo"] == 1.0

    for beat_id, sentences in BEATS:
        cues = timing[beat_id]["sentences"]
        assert [c["text"] for c in cues] == sentences
        clips = [voice.tone_s(s) + 2 * narration.EDGE_MARGIN_S for s in sentences]  # speech keeps 30 ms each side
        assert cues[0]["start"] == 0
        for cue, clip in zip(cues, clips):
            assert cue["end"] - cue["start"] == pytest.approx(clip, abs=1e-9)
        for a, b in zip(cues, cues[1:]):
            assert b["start"] - a["end"] == pytest.approx(narration.SENTENCE_PAUSE_S, abs=1e-9)
        assert timing[beat_id]["duration"] - cues[-1]["end"] == pytest.approx(narration.BEAT_PAUSE_S, abs=1e-9)

        samples = _samples(tmp_path / f"{beat_id}.wav")
        assert len(samples) / RATE == pytest.approx(timing[beat_id]["duration"], abs=1e-9)
        loud = np.abs(samples) > 0
        for cue, sentence in zip(cues, sentences):  # each tone starts EDGE_MARGIN_S after its cue starts
            begin = round(cue["start"] * RATE)
            onset = begin + int(np.argmax(loud[begin:]))
            assert onset - begin in (MARGIN, MARGIN + 1)  # sin(0) = 0 at the tone's first sample
            assert not loud[round(cue["end"] * RATE) - MARGIN + 1: round(cue["end"] * RATE)].any()
        assert (tmp_path / "sentences" / f"{beat_id}_1.wav").is_file()

    words = sum(narration.words(s) for _, ss in BEATS for s in ss)
    assert stats["words"] == words == 13
    speech_s = sum(c["end"] - c["start"] for b in timing.values() for c in b["sentences"])
    assert stats["speech_wpm"] == pytest.approx(60 * words / speech_s, abs=0.05)
    assert stats["narration_s"] == pytest.approx(sum(b["duration"] for b in timing.values()), abs=0.005)


def test_a_fast_voice_is_slowed_by_one_shared_tempo_to_the_target(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "synthesize", _voice(0.3))  # about 191 wpm of trimmed speech: tempo about 0.86
    timing, stats = asyncio.run(narration.narrate(BEATS, tmp_path))
    assert narration.MAX_SPEECH_WPM < stats["voice_wpm"] < narration.MAX_SPEECH_WPM / narration.MIN_TEMPO
    assert stats["tempo"] == pytest.approx(narration.MAX_SPEECH_WPM / stats["voice_wpm"], abs=1e-3)
    assert stats["speech_wpm"] == pytest.approx(narration.MAX_SPEECH_WPM, rel=0.01)
    lengths = [c["end"] - c["start"] for b in timing.values() for c in b["sentences"]]
    unstretched = [0.3 * len(s.split()) + 0.06 for _, ss in BEATS for s in ss]
    assert lengths == pytest.approx([u / stats["tempo"] for u in unstretched], abs=0.012)


def test_tempo_never_drops_below_the_floor_and_says_so(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(tts, "synthesize", _voice(0.1))
    with caplog.at_level(logging.ERROR, logger="edu.narration"):
        _, stats = asyncio.run(narration.narrate(BEATS, tmp_path))
    assert stats["tempo"] == narration.MIN_TEMPO
    assert any(r.levelno == logging.ERROR and "slowing it to 80%" in r.getMessage() for r in caplog.records)


def test_a_silent_sentence_is_an_error():
    with pytest.raises(tts.TTSError, match="silent"):
        narration.trim(np.zeros(RATE, np.int16))


@pytest.mark.parametrize("text, spoken", [
    ("$130 million", 5),  # one hundred thirty million dollars
    ("1989", 2),  # nineteen eighty-nine
    ("140°C", 5),  # one hundred forty degrees Celsius
    ("3x", 2),  # three times
    ("70%", 2),  # seventy percent
    ("2.5", 3),  # two point five
    ("1,250", 5),  # one thousand two hundred fifty
    ("$1.5 billion", 5),  # one point five billion dollars
    ("In 2026 the rate was 21%.", 9),
    ("plain words here", 3),
])
def test_words_counts_numbers_as_they_are_spoken(text, spoken):
    assert narration.words(text) == spoken


@pytest.mark.slow
def test_a_rendered_scene_plays_the_narration_at_its_synthesized_level(tmp_path, monkeypatch):
    # manim muxes the scene's audio as stereo AAC; a mono beat wav would be upmixed there 3 dB quieter
    monkeypatch.setattr(tts, "synthesize", _voice(0.4))
    timing, _ = asyncio.run(narration.narrate([("s1b1", ["Here is the pan."])], tmp_path / "audio"))
    beat = timing["s1b1"]
    scene_dir = tmp_path / "scene"
    scene_dir.mkdir()
    (scene_dir / "beats.json").write_text(json.dumps({"fps": 15, "beats": [
        {"id": "s1b1", "audio": "../audio/s1b1.wav", "duration": beat["duration"],
         "sentences": [{"start": c["start"], "end": c["end"]} for c in beat["sentences"]]}]}))
    (scene_dir / "scene.py").write_text(
        "from edscene import *\n\n\nclass Lesson(EdScene):\n    def construct(self):\n"
        "        with self.beat(\"s1b1\") as d:\n            self.play(FadeIn(Dot()), run_time=0.5)\n")
    padded = tmp_path / "padded.mp4"
    media.pad_audio_to_video(asyncio.run(runner.render(scene_dir, "Lesson", "l")).mp4, padded)
    left = subprocess.run(["ffmpeg", "-v", "error", "-i", str(padded), "-af", "pan=mono|c0=c0", "-f", "s16le",
                           "-ar", str(RATE), "-"], capture_output=True, check=True).stdout
    delivered = np.frombuffer(left, dtype=np.int16)
    spoken = slice(round((beat["sentences"][0]["start"] + 0.1) * RATE), round((beat["sentences"][0]["end"] - 0.1) * RATE))

    def db(x: np.ndarray) -> float:
        return 20 * np.log10(np.sqrt((x.astype(np.float64) ** 2).mean()))

    assert db(delivered[spoken]) == pytest.approx(db(_samples(tmp_path / "audio" / "s1b1.wav")[spoken]), abs=0.5)
