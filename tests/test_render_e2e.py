"""Real renders (slow): static check -> probe -> sandboxed -qh render of two scenes -> pad -> concat, then check that
checkpoint and caption times computed from timings.json land on the right frames and sounds of lesson.mp4."""

import asyncio
import json
import math
import re
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from PIL import Image, ImageColor
from conftest_render import LEAD_SILENCE, make_scene_dir

from edu import config
from edu.render import media, runner, static_check

pytestmark = pytest.mark.slow

FPS = 60
SCENES = {
    "lesson_s1.py": [("s1b1", 2.35), ("s1b2", 1.72), ("s1b3", 3.05)],
    "lesson_s2.py": [("s2b1", 1.9), ("s2b2", 2.2)],
}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("e2e")
    out = {"scenes": []}
    for fixture, beats in SCENES.items():
        scene_dir = make_scene_dir(root, fixture, beats)
        problems = static_check.check((scene_dir / "scene.py").read_text(), "Lesson", [b for b, _ in beats])
        t0 = time.perf_counter()
        probe = asyncio.run(runner.run_probe(scene_dir, "Lesson"))
        probe_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        render = asyncio.run(runner.render(scene_dir, "Lesson", "h"))
        render_s = time.perf_counter() - t0
        padded = scene_dir / "padded.mp4"
        media.pad_audio_to_video(render.mp4, padded)
        out["scenes"].append({"dir": scene_dir, "beats": beats, "problems": problems, "probe": probe,
                              "probe_s": probe_s, "render": render, "render_s": render_s, "padded": padded})
    out["lesson"] = root / "lesson.mp4"
    media.concat([s["padded"] for s in out["scenes"]], out["lesson"])
    offset = 0.0
    for s in out["scenes"]:
        s["offset"] = offset
        offset += media.duration(s["padded"])
    return out


def test_static_check_and_probe_pass_and_the_probe_predicts_the_render(built):
    for s in built["scenes"]:
        assert s["problems"] == []
        assert (s["probe"].ok, s["probe"].error, s["probe"].issues) == (True, None, [])
        assert s["probe_s"] < 5
        predicted = [(b["id"], b["start"], b["end"]) for b in s["probe"].beats]
        rendered = [(b["id"], b["start"], b["end"]) for b in s["render"].timings["beats"]]
        assert [p[0] for p in predicted] == [r[0] for r in rendered]
        assert all(math.isclose(p[1], r[1], abs_tol=1e-3) and math.isclose(p[2], r[2], abs_tol=1e-3)
                   for p, r in zip(predicted, rendered))


def test_render_is_1080p60_and_each_beat_lasts_its_audio_rounded_up_to_a_frame(built):
    for s in built["scenes"]:
        render = s["render"]
        info = media.probe_streams(render.mp4)
        assert (info["video"]["width"], info["video"]["height"], info["video"]["fps"]) == (1920, 1080, 60)
        assert info["audio"] is not None
        beats = render.timings["beats"]
        for (beat_id, audio), timing in zip(s["beats"], beats):
            assert timing["id"] == beat_id
            assert timing["end"] - timing["start"] == pytest.approx(math.ceil(audio * FPS - 1e-6) / FPS, abs=1e-6)
        assert all(a["end"] == pytest.approx(b["start"]) for a, b in zip(beats, beats[1:]))
        assert render.duration == pytest.approx(render.timings["duration"], abs=1 / FPS)
        assert not (s["dir"] / "media" / "videos").exists() and not (s["dir"] / "render.wav").exists()


def test_background_is_the_players_stage_color(built, tmp_path):
    frame = media.extract_frames(built["scenes"][0]["render"].mp4, [("f", 1.0)], tmp_path)[0]
    with Image.open(frame) as im:
        assert im.convert("RGB").getpixel((4, 4)) == ImageColor.getrgb(config.VIDEO_BG)


def test_lesson_is_the_exact_sum_of_its_scenes(built):
    info = media.probe_streams(built["lesson"])
    total = sum(media.duration(s["padded"]) for s in built["scenes"])
    assert info["video"]["start"] == 0
    assert info["video"]["duration"] == pytest.approx(total, abs=1 / FPS)
    assert info["video"]["frames"] == sum(media.probe_streams(s["padded"])["video"]["frames"] for s in built["scenes"])


def test_checkpoint_times_from_timings_show_the_scene_frames(built, tmp_path):
    s2 = built["scenes"][1]
    for timing in s2["render"].timings["beats"]:
        t_scene = timing["end"] - 0.5 / FPS
        lesson_frame = media.extract_frames(built["lesson"], [("l", s2["offset"] + t_scene)], tmp_path)[0].read_bytes()
        scene_frame = media.extract_frames(s2["render"].mp4, [("s", t_scene)], tmp_path)[0].read_bytes()
        assert lesson_frame == scene_frame, timing
        before = media.extract_frames(built["lesson"], [("b", s2["offset"] + t_scene - 1 / FPS)], tmp_path)[0]
        assert before.read_bytes() != lesson_frame


def test_narration_starts_where_timings_say(built):
    err = subprocess.run(["ffmpeg", "-i", str(built["lesson"]), "-af", "silencedetect=n=-40dB:d=0.1", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    onsets = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", err)]
    expected = [s["offset"] + b["start"] + LEAD_SILENCE for s in built["scenes"] for b in s["render"].timings["beats"]]
    assert onsets == pytest.approx(expected, abs=0.004)


def test_render_errors_are_categorized(tmp_path):
    latex = make_scene_dir(tmp_path, "latex_undefined.py", [("s1b1", 1.0)])
    with pytest.raises(runner.RenderError) as err:
        asyncio.run(runner.render(latex, "Lesson", "l"))
    assert err.value.category == "latex"
    fps = make_scene_dir(tmp_path, "fps_override.py", [("s1b1", 1.0)])
    with pytest.raises(runner.RenderError) as err:
        asyncio.run(runner.render(fps, "Lesson", "l"))
    assert err.value.category == "output"
    assert "at 24 fps, expected 854x480 at 15 fps" in err.value.tail


def test_render_of_an_escaping_scene_is_contained(tmp_path):
    with tempfile.TemporaryDirectory(dir="/private/tmp") as d, socket.socket() as listener:
        outside = Path(d)
        (outside / ".env").write_text("SECRET=1\n")
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        scene_dir = make_scene_dir(tmp_path, "malicious.py", [("s1b1", 1.0)], replace={
            "OUTSIDE": outside, "PORT": listener.getsockname()[1], "REAL_HOME": Path.home(), "ENV_FILE": outside / ".env",
        })
        result = asyncio.run(runner.render(scene_dir, "Lesson", "l"))
        assert result.mp4.is_file()
        escape = json.loads((scene_dir / "escape.json").read_text())
        assert all(v.startswith("blocked:") for k, v in escape.items() if k != "env_keys"), escape
        assert sorted(p.name for p in outside.iterdir()) == [".env"]
