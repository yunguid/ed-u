"""The sandboxed dry-run probe on hand-written scenes: timing, layout issues, overruns and error categories."""

import asyncio
import json
import time

import pytest
from conftest_render import FIXTURES, make_scene_dir

from edu.render import runner, static_check

THREE = [("s1b1", 2.0), ("s1b2", 1.5), ("s1b3", 2.0)]
ONE = [("s1b1", 2.0)]
CASES = {
    "layout_bad.py": THREE,
    "layout_ok.py": THREE,
    "trackers.py": [("s1b1", 2.0), ("s1b2", 1.5)],
    "latex_percent.py": ONE,
    "latex_undefined.py": ONE,
    "manim_misuse.py": ONE,
    "python_error.py": ONE,
    "beats_swapped.py": [("s1b1", 1.0), ("s1b2", 1.0)],
    "beats_unused.py": THREE,
    "math_bare.py": ONE,
}


@pytest.fixture(scope="module")
def probes(tmp_path_factory):
    """Probe the good lesson alone (timed), then every other fixture concurrently."""
    root = tmp_path_factory.mktemp("probe")
    lesson = make_scene_dir(root, "lesson_s1.py", [("s1b1", 2.4), ("s1b2", 1.8), ("s1b3", 3.0)])
    t0 = time.perf_counter()
    results = {"lesson_s1.py": asyncio.run(runner.run_probe(lesson, "Lesson"))}
    seconds = time.perf_counter() - t0
    dirs = {name: make_scene_dir(root, name, beats) for name, beats in CASES.items()}

    async def run_all():
        return await asyncio.gather(*(runner.run_probe(d, "Lesson") for d in dirs.values()))

    results.update(zip(dirs, asyncio.run(run_all())))
    return results, seconds, lesson


def kinds(result, severity="must_fix"):
    return sorted({(i["kind"], i["beat_id"]) for i in result.issues if i["severity"] == severity})


def test_good_scene_passes_quickly_with_beat_timing(probes):
    results, seconds, lesson = probes
    r = results["lesson_s1.py"]
    assert seconds < 5
    assert (r.ok, r.error, r.issues) == (True, None, [])
    assert [b["id"] for b in r.beats] == ["s1b1", "s1b2", "s1b3"]
    for b, audio in zip(r.beats, (2.4, 1.8, 3.0)):
        assert b["audio"] == audio and b["overrun"] == 0
        assert audio <= b["end"] - b["start"] <= audio + 2 / 60
    assert r.duration == pytest.approx(7.2, abs=2 / 60)
    assert json.loads((lesson / "probe.json").read_text())["ok"] is True


def test_layout_problems_are_reported_per_beat(probes):
    r = probes[0]["layout_bad.py"]
    assert r.ok is False and r.error is None
    assert kinds(r) == [("off_frame", "s1b1"), ("stale_overlap", "s1b2"), ("text_overlap", "s1b1")]
    off = next(i for i in r.issues if i["kind"] == "off_frame")
    assert "Text('The derivative measures" in off["objects"][0]
    stale = {tuple(i["objects"]) for i in r.issues if i["kind"] == "stale_overlap"}
    assert {o[0] for o in stale} == {"Axes"} and len(stale) == 2
    assert [b["overrun"] for b in r.beats] == [0, 0, pytest.approx(1.0, abs=0.02)]


def test_intentional_overlaps_and_dimmed_objects_are_allowed(probes):
    r = probes[0]["layout_ok.py"]
    assert (r.ok, r.error, r.issues) == (True, None, [])


def test_value_trackers_images_and_point_clouds_probe_cleanly(probes):
    r = probes[0]["trackers.py"]
    assert (r.ok, r.error, r.issues) == (True, None, [])
    assert [b["id"] for b in r.beats] == ["s1b1", "s1b2"]


def test_math_needs_no_import(probes):
    r = probes[0]["math_bare.py"]
    assert (r.ok, r.error, r.issues) == (True, None, [])
    assert static_check.check((FIXTURES / "math_bare.py").read_text(), "Lesson", ["s1b1"]) == []


@pytest.mark.parametrize(
    ("fixture", "category", "needle", "in_construct"),
    [
        ("latex_percent.py", "latex", r"write \% instead", True),
        ("latex_undefined.py", "latex", "! Undefined control sequence.", True),
        ("manim_misuse.py", "manim", "Use Mobject.animate instead", True),
        ("python_error.py", "python", "NameError: name 'ShowCreation' is not defined", True),
        ("beats_swapped.py", "beats", "beat 's1b2' used out of order: expected 's1b1'", True),
        ("beats_unused.py", "beats", "beats never used: ['s1b2', 's1b3']", False),
    ],
)
def test_errors_are_categorized_with_a_useful_tail(probes, fixture, category, needle, in_construct):
    r = probes[0][fixture]
    assert r.ok is False
    assert r.error["category"] == category
    assert needle in r.error["tail"]
    assert ('File "scene.py", line' in r.error["tail"]) is in_construct
    assert len(r.error["tail"].splitlines()) <= 25
