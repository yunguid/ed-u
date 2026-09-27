"""EdScene.sentence(n): misuse fails the probe with a beats error, and in a real 60 fps render each sentence's
animation starts on the last frame at or before the sentence's first sound (under one frame early, never late)."""

import asyncio
import re
import subprocess

import pytest
from conftest_render import make_scene_dir
from PIL import Image

from edu.render import media, runner, static_check

FPS = 60
MISUSE = {
    "backwards": ("        with self.beat(\"s1b1\") as d:\n            self.sentence(2)\n            self.sentence(1)",
                  "self.sentence(1) in beat 's1b1' came after self.sentence(2); call each sentence once"),
    "repeated": ("        with self.beat(\"s1b1\") as d:\n            self.sentence(1)\n            self.sentence(1)",
                 "self.sentence(1) in beat 's1b1' came after self.sentence(1)"),
    "out_of_range": ("        with self.beat(\"s1b1\") as d:\n            self.sentence(3)",
                     "self.sentence(3) in beat 's1b1': this beat has sentences 1 to 2"),
    "outside": ("        self.sentence(1)\n        with self.beat(\"s1b1\") as d:\n            self.play(Create(dot))",
                "self.sentence(1) was called outside a beat"),
}


def test_sentence_misuse_is_a_beats_error_in_the_probe(tmp_path):
    dirs = {
        case: make_scene_dir(tmp_path / case, "sentences_misuse.py", [("s1b1", 2.0)], replace={"BODY": body},
                             sentences={"s1b1": [0.05, 1.0]})
        for case, (body, _) in MISUSE.items()
    }
    for scene_dir in dirs.values():
        assert static_check.check((scene_dir / "scene.py").read_text(), "Lesson", ["s1b1"]) == []

    async def run_all():
        return await asyncio.gather(*(runner.run_probe(d, "Lesson") for d in dirs.values()))

    for case, result in zip(dirs, asyncio.run(run_all())):
        assert not result.ok and result.error["category"] == "beats", (case, result.error)
        assert MISUSE[case][1] in result.error["tail"], (case, result.error["tail"])


BEATS = [("s1b1", 2.4), ("s1b2", 2.6)]
STARTS = {"s1b1": [0.05, 1.23], "s1b2": [0.05, 0.87, 1.71]}  # none on a frame boundary
COLORS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255)]


def _center(mp4, t, out_dir, name) -> tuple[int, int, int]:
    with Image.open(media.extract_frames(mp4, [(name, t)], out_dir)[0]) as im:
        return im.convert("RGB").getpixel((im.width // 2, im.height // 2))


def _close(a, b) -> bool:
    return all(abs(x - y) <= 24 for x, y in zip(a, b))


@pytest.mark.slow
def test_each_sentence_starts_on_the_frame_of_its_first_sound(tmp_path):
    scene_dir = make_scene_dir(tmp_path, "sentences_sync.py", BEATS, sentences=STARTS)
    probe = asyncio.run(runner.run_probe(scene_dir, "Lesson"))
    assert probe.ok, (probe.error, probe.issues)
    render = asyncio.run(runner.render(scene_dir, "Lesson", "h"))
    padded = scene_dir / "padded.mp4"
    media.pad_audio_to_video(render.mp4, padded)

    beat_start = {b["id"]: b["start"] for b in render.timings["beats"]}
    err = subprocess.run(["ffmpeg", "-i", str(padded), "-af", "silencedetect=n=-40dB:d=0.05", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    end = media.duration(padded)  # silencedetect also reports the trailing silence ending at the end of the file
    onsets = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", err) if float(x) < end - 0.05]
    expected = [beat_start[b] + a for b, _ in BEATS for a in STARTS[b]]
    assert onsets == pytest.approx(expected, abs=0.004)

    k, early = 0, []
    for beat_id, _ in BEATS:
        for a in STARTS[beat_id]:
            frame = round(beat_start[beat_id] * FPS) + int(a * FPS + 1e-6)
            assert _close(_center(padded, (frame + 0.5) / FPS, tmp_path / "f", f"on{k}"), COLORS[k]), k
            assert not _close(_center(padded, (frame - 0.5) / FPS, tmp_path / "f", f"before{k}"), COLORS[k]), k
            early.append(onsets[k] - frame / FPS)
            k += 1
    assert all(0 <= e < 1 / FPS for e in early), early
