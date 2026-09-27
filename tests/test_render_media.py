import re
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from edu.render import media

FPS = 60
FRAME = 1 / FPS


TONE_AT = 0.5


def segment(path: Path, source: str, video_s: float, audio_s: float | None) -> Path:
    """An mp4 laid out like manim's: h264 from t=0 and AAC whose priming is baked in (muxed from raw ADTS, so no
    edit list hides it). The audio is silent until TONE_AT, then a tone; it may be shorter or longer than the
    video, or missing."""
    video = ["-f", "lavfi", "-i", f"{source}=size=320x180:rate={FPS}:duration={video_s}"]
    if audio_s is None:
        subprocess.run(["ffmpeg", "-v", "error", "-y", *video, "-c:v", "libx264", "-bf", "0", "-pix_fmt", "yuv420p",
                        str(path)], check=True)
        return path
    adts = path.with_suffix(".aac")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={TONE_AT}",
         "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={audio_s - TONE_AT}",
         "-filter_complex", "[0][1]concat=n=2:v=0:a=1", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(adts)],
        check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", *video, "-i", str(adts), "-map", "0:v", "-map", "1:a",
                    "-c:v", "libx264", "-bf", "0", "-pix_fmt", "yuv420p", "-c:a", "copy", str(path)], check=True)
    return path


def tone_onsets(mp4: Path) -> list[float]:
    err = subprocess.run(["ffmpeg", "-i", str(mp4), "-af", "silencedetect=n=-40dB:d=0.1", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    return [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", err)]


def frame_at(mp4: Path, t: float, out_dir: Path, name: str) -> bytes:
    return media.extract_frames(mp4, [(name, t)], out_dir)[0].read_bytes()


@pytest.fixture
def segments(tmp_path: Path) -> list[Path]:
    return [
        segment(tmp_path / "a.mp4", "testsrc", 2.0, 1.5),
        segment(tmp_path / "b.mp4", "testsrc2", 1.5, 2.2),
        segment(tmp_path / "c.mp4", "testsrc", 1.0, None),
    ]


def test_duration_is_the_video_stream_not_a_longer_audio_track(segments):
    assert media.probe_streams(segments[1])["duration"] == pytest.approx(2.2, abs=0.05)
    assert media.duration(segments[1]) == pytest.approx(1.5, abs=1e-3)


def test_padding_makes_audio_match_video(segments, tmp_path):
    for src in segments:
        dst = tmp_path / f"padded_{src.name}"
        media.pad_audio_to_video(src, dst)
        info = media.probe_streams(dst)
        assert info["video"]["duration"] == pytest.approx(media.duration(src), abs=1e-3)
        assert info["audio"] is not None
        assert abs(info["audio"]["duration"] - info["video"]["duration"]) < 0.03
        assert (info["audio"]["rate"], info["audio"]["channels"]) == (48000, 2)


def test_concat_is_exact_and_offsets_from_segment_durations_land_on_the_right_frames(segments, tmp_path):
    padded = []
    for src in segments:
        padded.append(tmp_path / f"padded_{src.name}")
        media.pad_audio_to_video(src, padded[-1])
    lesson = tmp_path / "lesson.mp4"
    media.concat(padded, lesson)

    lengths = [media.duration(p) for p in padded]
    info = media.probe_streams(lesson)
    assert info["video"]["start"] == 0
    assert info["video"]["duration"] == pytest.approx(sum(lengths), abs=FRAME)
    assert info["video"]["frames"] == sum(media.probe_streams(p)["video"]["frames"] for p in padded)
    assert abs(info["audio"]["duration"] - info["video"]["duration"]) < 0.05
    assert lesson.read_bytes()[4:8] == b"ftyp" and lesson.read_bytes().find(b"moov") < lesson.read_bytes().find(b"mdat")

    frames = tmp_path / "frames"
    offset_b = lengths[0]
    for k in (0, 17, 60, 89):
        local = (k + 0.5) * FRAME
        assert frame_at(lesson, offset_b + local, frames, f"l{k}") == frame_at(padded[1], local, frames, f"b{k}")
    assert frame_at(lesson, offset_b - 0.5 * FRAME, frames, "a_end") == frame_at(padded[0], lengths[0] - 0.5 * FRAME, frames, "a_last")
    assert frame_at(lesson, offset_b + 0.5 * FRAME, frames, "x") != frame_at(lesson, offset_b + 1.5 * FRAME, frames, "y")


def test_narration_lands_on_the_timeline_after_pad_and_concat(segments, tmp_path):
    assert tone_onsets(segments[0])[0] == pytest.approx(TONE_AT + 1024 / 48000, abs=0.003)
    padded = []
    for src in segments[:2]:
        padded.append(tmp_path / f"padded_{src.name}")
        media.pad_audio_to_video(src, padded[-1])
        assert media.probe_streams(padded[-1])["video"]["start"] == 0
    assert tone_onsets(padded[0])[0] == pytest.approx(TONE_AT, abs=0.003)
    lesson = tmp_path / "lesson.mp4"
    media.concat(padded, lesson)
    onsets = tone_onsets(lesson)
    assert onsets[0] == pytest.approx(TONE_AT, abs=0.003)
    assert onsets[1] == pytest.approx(media.duration(padded[0]) + TONE_AT, abs=0.003)


def test_concat_refuses_segments_that_cannot_be_joined(segments, tmp_path):
    small = tmp_path / "small.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=160x90:rate={FPS}:duration=1",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(small)], check=True)
    padded = []
    for src in (segments[0], small):
        padded.append(tmp_path / f"padded_{src.name}")
        media.pad_audio_to_video(src, padded[-1])
    with pytest.raises(media.MediaError, match="cannot be joined"):
        media.concat(padded, tmp_path / "lesson.mp4")
    with pytest.raises(media.MediaError, match="run pad_audio_to_video first"):
        media.concat([segments[2]], tmp_path / "lesson.mp4")


def test_extract_frames_clamps_times_past_the_end(segments, tmp_path):
    shots = media.extract_frames(segments[0], [("end", 2.0), ("late", 9.0), ("start", 0.0)], tmp_path / "f")
    assert [p.name for p in shots] == ["end.png", "late.png", "start.png"]
    assert shots[0].read_bytes() == shots[1].read_bytes() != shots[2].read_bytes()


def test_write_vtt(tmp_path):
    path = tmp_path / "captions.vtt"
    media.write_vtt([(0.0, 2.4, "The slope <is> rise & run."), (3725.5, 3727.25, "line one\n\nline two")], path)
    assert path.read_text() == (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:02.400\nThe slope &lt;is&gt; rise &amp; run.\n\n"
        "01:02:05.500 --> 01:02:07.250\nline one line two\n"
    )


def test_sentence_cues_run_from_each_first_word_to_the_next_and_the_last_one_to_the_beat_end(tmp_path):
    # a beat that starts 10 s into the video; offsets are from edu.narration (speech ends before each pause)
    spoken = [{"start": 0.03, "end": 1.9}, {"start": 2.28, "end": 4.1}, {"start": 4.48, "end": 5.0}]
    unread = tmp_path / "no.wav"  # sentences that fit one cue never need the audio
    cues = media.sentence_cues(10.0, 15.62, spoken, ["One.", "Two.", "Three."], unread)
    assert [text for _, _, text in cues] == ["One.", "Two.", "Three."]
    assert [a for a, _, _ in cues] == pytest.approx([10.03, 12.28, 14.48])
    assert all(a[1] == b[0] for a, b in zip(cues, cues[1:]))
    assert cues[-1][1] == 15.62
    with pytest.raises(ValueError):
        media.sentence_cues(10.0, 15.62, spoken, ["One.", "Two."], unread)


@pytest.mark.parametrize("sentence, chunks", [
    # from docs/v2/teachers/examples: a comma that leaves both halves fitting wins
    ("Say you bought a bond last year that pays five percent, and this morning new bonds started paying six.",
     ["Say you bought a bond last year that pays five percent,", "and this morning new bonds started paying six."]),
    # no single break fits both halves: the middle-most comma, then the half that is still too long splits before
    # "when" rather than between two words
    ("Nobody will pay full price for five percent when the same money buys six percent from the next seller, so "
     "the only way to sell is to drop your price until the two deals come out even.",
     ["Nobody will pay full price for five percent", "when the same money buys six percent from the next seller,",
      "so the only way to sell is to drop your price until the two deals come out even."]),
    # no punctuation: before the conjunction
    ("The droplets stay apart for weeks in the fridge because every one of them wears a coat of molecules from the "
     "yolk.",
     ["The droplets stay apart for weeks in the fridge", "because every one of them wears a coat of molecules from "
      "the yolk."]),
    # no clause break at all: the word boundary nearest the middle
    ("Twelve identical cashiers working steadily through a very long afternoon shift at the big downtown grocery "
     "store near the station.",
     ["Twelve identical cashiers working steadily through a very long", "afternoon shift at the big downtown "
      "grocery store near the station."]),
    ("It fits in one cue.", ["It fits in one cue."]),
])
def test_caption_chunks_split_long_sentences_at_clause_breaks(sentence, chunks):
    got = media.caption_chunks(sentence)
    assert got == chunks
    assert all(len(c) <= media.MAX_CUE_CHARS for c in got)
    assert " ".join(got) == sentence


def _beat_wav(path: Path, speech: list[tuple[float, float]], length: float) -> Path:
    """A stereo 48 kHz beat wav: a tone during each (start, end) interval, digital silence elsewhere."""
    rate = 48000
    t = np.arange(round(length * rate)) / rate
    on = np.zeros_like(t, dtype=bool)
    for a, b in speech:
        on |= (t >= a) & (t < b)
    samples = (0.3 * 32767 * np.sin(2 * np.pi * 220 * t) * on).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(samples, 2).tobytes())
    return path


def test_a_long_sentence_becomes_cues_that_start_where_speech_resumes_after_a_pause(tmp_path):
    first = "Say you bought a bond last year that pays five percent,"
    second = "and this morning new bonds started paying six."
    # speech 0.03-5.03 s; the char-share estimate for the second cue is 0.03 + 5 * 55 / 101 = 2.75 s. The 250 ms
    # pause from 2.8 s is the one to snap to (the cue starts where it ends); the 100 ms one is too short to count.
    wav = _beat_wav(tmp_path / "b.wav", [(0.03, 2.65), (2.75, 2.8), (3.05, 5.03)], 5.6)
    cues = media.sentence_cues(20.0, 25.6, [{"start": 0.03, "end": 5.03}], [f"{first} {second}"], wav)
    assert [text for _, _, text in cues] == [first, second]
    assert [a for a, _, _ in cues] == pytest.approx([20.03, 23.05])
    assert cues[0][1] == cues[1][0] and cues[1][1] == 25.6


def test_a_cue_keeps_its_estimate_when_no_pause_is_near(tmp_path):
    sentence = "Say you bought a bond last year that pays five percent, and this morning new bonds started paying six."
    wav = _beat_wav(tmp_path / "b.wav", [(0.03, 1.5), (1.8, 5.03)], 5.6)  # the only pause ends 1.25 s early
    cues = media.sentence_cues(0.0, 5.6, [{"start": 0.03, "end": 5.03}], [sentence], wav)
    assert [a for a, _, _ in cues] == pytest.approx([0.03, 0.03 + 5 * 55 / 101])


def test_a_cue_snaps_to_the_end_of_a_long_pause_that_holds_its_estimate(tmp_path):
    # measured on OpenAI narration: the pause at a clause break often runs 0.4-0.7 s and the char-share estimate
    # lands inside it, more than SNAP_S before the next word
    sentence = "Say you bought a bond last year that pays five percent, and this morning new bonds started paying six."
    wav = _beat_wav(tmp_path / "b.wav", [(0.03, 2.5), (3.3, 5.03)], 5.6)
    cues = media.sentence_cues(0.0, 5.6, [{"start": 0.03, "end": 5.03}], [sentence], wav)
    assert [a for a, _, _ in cues] == pytest.approx([0.03, 3.3])
