"""Regression tests for render static_check, probe_runner, media, repair prompt, numeric, assignments, and repo hygiene."""

import asyncio
import json
import math
import os
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from edu import assignments, numeric
from edu.assignments import AssignmentSpec, DataItem, NumericField, Step, UploadSlot, learner_solution, validate_spec
from edu.render import media, probe_runner, static_check

REPO_ROOT = Path(__file__).resolve().parents[1]
TRIALS = Path(__file__).resolve().parent / "fixtures" / "uploads" / "trials"
LBO = AssignmentSpec.model_validate_json((TRIALS / "specs/lbo.json").read_text())
BEATS = ["s1b1", "s1b2"]


def _scene(body: str, prelude: str = "", extra_methods: str = "", construct_def: str = "def construct(self):") -> str:
    indented = "\n".join("        " + line for line in body.strip().splitlines()) if body.strip() else "        pass"
    return f"""from edscene import *
{prelude}

class Lesson(EdScene):
{extra_methods}
    {construct_def}
{indented}
        with self.beat("s1b1") as d:
            s = self.sentence(1)
            self.play(Create(Circle()), run_time=0.5 * s)
        with self.beat("s1b2") as d:
            s = self.sentence(1)
            self.wait(0.5 * s)
"""


# ---------------------------------------------------------------- repo hygiene


def test_stray_render_media_svgs_removed_and_gitignored():
    assert not (REPO_ROOT / "src" / "edu" / "render" / "media").exists()
    gitignore_lines = [line.strip() for line in (REPO_ROOT / ".gitignore").read_text().splitlines()]
    assert "src/edu/render/media/" in gitignore_lines
    assert ".claude/" not in gitignore_lines


# ---------------------------------------------------------------- static_check


def test_local_variables_named_load_and_save_are_allowed():
    body = """
load = 120.0
save = 35.0
net = load - save
bar = Rectangle(width=1.0, height=net / 50.0)
"""
    helper = "    def compute(self, load, save):\n        return load + save\n"
    assert static_check.check(_scene(body, extra_methods=helper), "Lesson", BEATS) == []


@pytest.mark.parametrize(
    ("snippet", "needle"),
    [
        ('np.load("/tmp/x.npy")', "`load`"),
        ('np.save("/tmp/x.npy", np.zeros(2))', "`save`"),
        ('np.loadtxt("/tmp/x.txt")', "`loadtxt`"),
        ('np.zeros(2).tofile("/tmp/x.bin")', "`tofile`"),
        ('pickle.load(f)', "`load`"),
    ],
)
def test_attribute_file_io_calls_remain_rejected(snippet, needle):
    problems = static_check.check(_scene(snippet, prelude="import numpy as np"), "Lesson", BEATS)
    assert any(needle in p and "file I/O" in p for p in problems), problems


@pytest.mark.parametrize("method", ["_beats", "_hold"])
def test_overriding_internal_beat_methods_is_rejected(method):
    extra = f"    def {method}(self, *args):\n        return []\n"
    problems = static_check.check(_scene("pass", extra_methods=extra), "Lesson", BEATS)
    assert any(f"do not override `{method}`" in p for p in problems), problems


def test_async_construct_is_rejected():
    problems = static_check.check(_scene("pass", construct_def="async def construct(self):"), "Lesson", BEATS)
    assert any("async def" in p for p in problems), problems


@pytest.mark.parametrize(
    "api_usage",
    [
        "ShowCreationThenDestruction(Circle())",
        "OldTex('x')",
        "OldTexText('x')",
        "FadeOutAndShift(Circle())",
        "self.setup_axes()",
        "ApplyMethod(Circle().shift, UP)",
        "x = ThreeDScene",
        "x = MovingCameraScene",
        "w = FRAME_WIDTH",
        "h = FRAME_HEIGHT",
        "x = InteractiveScene",
        "x = PiCreature()",
        "x = TexText('hi')",
    ],
)
def test_expanded_removed_manim_apis_are_rejected(api_usage):
    problems = static_check.check(_scene(api_usage), "Lesson", BEATS)
    assert problems, f"expected {api_usage!r} to be rejected"
    assert any("ManimCE 0.21" in p for p in problems), problems


@pytest.mark.parametrize(
    "snippet",
    [
        "self.wait(0)",
        "self.wait(0.0)",
        "self.wait(-0.5)",
        "self.wait(duration=0)",
        "self.wait(duration=0.0)",
        "self.play(FadeIn(Dot()), run_time=0)",
        "self.play(FadeIn(Dot()), run_time=0.0)",
        "self.play(FadeIn(Dot()), run_time=-1)",
    ],
)
def test_zero_and_negative_waits_or_run_times_are_rejected(snippet):
    problems = static_check.check(_scene(snippet), "Lesson", BEATS)
    assert problems, f"expected {snippet!r} to be rejected"


def test_default_wait_and_positive_run_time_are_allowed():
    body = """
self.wait()
self.wait(0.5)
self.play(FadeIn(Dot()), run_time=0.5)
"""
    assert static_check.check(_scene(body), "Lesson", BEATS) == []


def test_bare_black_constant_is_rejected_but_string_black_is_allowed():
    bad = static_check.check(_scene("d = Dot(color=BLACK)"), "Lesson", BEATS)
    assert any("`BLACK`" in p for p in bad), bad
    ok = static_check.check(_scene('label = Text("BLACK")'), "Lesson", BEATS)
    assert ok == []


# ---------------------------------------------------------------- probe_runner


def test_probe_categorize_covers_all_error_categories():
    class BeatOrderError(Exception):
        pass

    assert probe_runner.categorize(BeatOrderError("out of order")) == "beats"
    assert probe_runner.categorize(ValueError("latex error converting to dvi")) == "latex"
    assert probe_runner.categorize(RuntimeError("No such file or directory: 'latex'")) == "latex"

    try:
        raise KeyError("plain bug")
    except KeyError as exc:
        assert probe_runner.categorize(exc) == "python"

    import manim

    try:
        manim.Mobject().shift("not-a-vector")
    except Exception as exc:
        assert probe_runner.categorize(exc) == "manim"

    try:
        code = compile("raise ValueError('tex failure')", "/tmp/manim/utils/tex_file_writing.py", "exec")
        exec(code, {})
    except ValueError as exc:
        assert probe_runner.categorize(exc) == "latex"


def test_probe_tail_parses_latex_log_paths_with_spaces_and_appends_dvi_hint(tmp_path):
    spaced_dir = tmp_path / "my scene folder"
    spaced_dir.mkdir()
    log_path = spaced_dir / "eq with space.log"
    log_path.write_text(
        "This is pdfTeX\n"
        "! Undefined control sequence.\n"
        "l.12 \\boguscmd\n"
        "The control sequence at the end of the top line\n"
        "was never defined.\n"
    )
    try:
        raise ValueError(
            "latex error converting to dvi. See log output above or the log file: "
            f"{log_path}"
        )
    except ValueError as exc:
        tail = probe_runner._tail(exc)
    assert "LaTeX log:" in tail
    assert "! Undefined control sequence." in tail
    assert r"l.12 \boguscmd" in tail

    try:
        raise ValueError("dvisvgm: does not support converting .dvi files to SVG")
    except ValueError as exc:
        dvi_tail = probe_runner._tail(exc)
    assert probe_runner.DVI_HINT in dvi_tail


def test_probe_tail_keeps_innermost_scene_frame_when_traceback_is_deep():
    # Distinct call sites avoid Python's "[Previous line repeated N more times]" collapsing.
    fns: list = []

    def leaf():
        raise RuntimeError("boom at bottom")

    fns.append(leaf)
    for idx in range(20):
        prev = fns[-1]
        ns_fn: dict = {"prev": prev}
        exec(f"def step_{idx}():\n    return prev()\n", ns_fn)
        fns.append(ns_fn[f"step_{idx}"])

    try:
        exec(compile("top()", "scene.py", "exec"), {"top": fns[-1]})
    except RuntimeError as exc:
        tail = probe_runner._tail(exc)
    assert 'File "scene.py", line 1' in tail
    assert "  ..." in tail
    assert "RuntimeError: boom at bottom" in tail


def test_probe_check_skips_redundant_frozen_wait_frames_safely(tmp_path, monkeypatch):
    import manim

    monkeypatch.setattr(manim.config, "media_dir", str(tmp_path / "media"))
    probe = probe_runner.Probe()
    cross_calls = 0
    original_crosses = probe._crosses

    def counting_crosses(shape, box):
        nonlocal cross_calls
        cross_calls += 1
        return original_crosses(shape, box)

    monkeypatch.setattr(probe, "_crosses", counting_crosses)

    txt = manim.Text("Hello")
    rect = manim.Rectangle(width=4, height=2)

    # Beat 1: animated frame adds text
    s1 = SimpleNamespace(
        _open_beat="s1b1", _next_beat=1, time=0.5, mobjects=[txt],
        is_current_animation_frozen_frame=lambda: False,
    )
    probe.check(s1)

    # Beat 2: animated frame adds rectangle overlapping text -> triggers Bezier crossing check
    s2 = SimpleNamespace(
        _open_beat="s1b2", _next_beat=2, time=1.5, mobjects=[txt, rect],
        is_current_animation_frozen_frame=lambda: False,
    )
    probe.check(s2)
    assert cross_calls == 1

    # Frozen wait frame with identical mobjects and epoch -> skipped completely (no extra _crosses call)
    s2_frozen = SimpleNamespace(
        _open_beat="s1b2", _next_beat=2, time=2.5, mobjects=[txt, rect],
        is_current_animation_frozen_frame=lambda: True,
    )
    probe.check(s2_frozen)
    assert cross_calls == 1

    # Scene without is_current_animation_frozen_frame or with animations=None does not crash
    s_minimal = SimpleNamespace(_open_beat="s1b2", _next_beat=2, time=3.0, mobjects=[txt])
    probe.check(s_minimal)
    s_no_anims = SimpleNamespace(
        _open_beat="s1b2", _next_beat=2, time=3.1, mobjects=[txt], animations=None,
        is_current_animation_frozen_frame=lambda: (_ for _ in ()).throw(AssertionError("should not be called")),
    )
    probe.check(s_no_anims)


# ---------------------------------------------------------------- media


def _tone_wav(path: Path, speech: list[tuple[float, float]], length: float) -> Path:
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


def test_sentence_cues_empty_sentences_returns_empty_list(tmp_path):
    assert media.sentence_cues(10.0, 15.0, [], [], tmp_path / "missing.wav") == []
    with pytest.raises(ValueError):
        media.sentence_cues(10.0, 15.0, [{"start": 0.0, "end": 1.0}], [], tmp_path / "missing.wav")


def test_sentence_cues_snapping_stays_monotonic_and_never_creates_backwards_cues(tmp_path):
    # Three-chunk sentence over 5.0 s: chunk 2 estimate ~1.2 s, chunk 3 estimate ~3.3 s.
    # A very long pause [1.0, 3.8] holds chunk 2's estimate and snaps chunk 2 past chunk 3's estimate.
    sentence = (
        "Nobody will pay full price for five percent when the same money buys six percent from the next seller, "
        "so the only way to sell is to drop your price until the two deals come out even."
    )
    assert len(media.caption_chunks(sentence)) == 3
    wav = _tone_wav(tmp_path / "long_pause.wav", [(0.03, 1.0), (3.8, 5.03)], 5.6)
    cues = media.sentence_cues(10.0, 15.6, [{"start": 0.03, "end": 5.03}], [sentence], wav)
    assert len(cues) == 3
    for s, e, _ in cues:
        assert 10.0 <= s <= e <= 15.6
    assert all(a[1] == b[0] for a, b in zip(cues, cues[1:]))
    assert cues[-1][1] == 15.6

    # Spoken timestamps past beat end or out of order also stay clamped and monotonic.
    clamped = media.sentence_cues(
        5.0, 6.0,
        [{"start": 0.8, "end": 1.5}, {"start": 0.6, "end": 2.0}],
        ["First.", "Second."],
        tmp_path / "unused.wav",
    )
    assert all(5.0 <= s <= e <= 6.0 for s, e, _ in clamped)
    assert clamped[0][1] == clamped[1][0] and clamped[-1][1] == 6.0


def test_media_run_raises_media_error_on_timeout():
    with pytest.raises(media.MediaError, match="timed out"):
        media._run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.05)


# ---------------------------------------------------------------- repair prompt


def test_repair_prompt_matches_v2_sentence_timing():
    text = (REPO_ROOT / "src" / "edu" / "prompts" / "repair.md").read_text()
    assert "self.sentence(n)" in text
    assert "0.85 * s" in text
    assert "fractions of `d`" not in text


# ---------------------------------------------------------------- numeric


def test_irr_handles_many_cash_flows_without_underflow_or_overflow():
    r_120 = numeric._irr(-100.0, *([2.0] * 120))
    assert math.isfinite(r_120)
    assert sum(f / (1 + r_120) ** t for t, f in enumerate((-100.0, *([2.0] * 120)))) == pytest.approx(0.0, abs=1e-9)

    r_500 = numeric._irr(-100.0, *([2.0] * 500))
    assert math.isfinite(r_500)
    assert r_500 == pytest.approx(0.02, rel=1e-4)

    # Large magnitudes and trailing zeros and reversed sign order
    assert numeric._irr(-1e200, 1.25e200) == pytest.approx(0.25, abs=1e-12)
    assert numeric._irr(-100.0, 50.0, 0.0, 0.0, 0.0) == pytest.approx(-0.5, abs=1e-12)
    assert numeric._irr(100.0, -110.0) == pytest.approx(0.1, abs=1e-12)

    with pytest.raises(numeric.ExprError, match="no root"):
        numeric._irr(-1.0, 100.0)  # true IRR is 9900%, outside (-99.99%, 1000%)


@pytest.mark.parametrize(
    ("raw", "expected_val", "expected_pct"),
    [
        ("(10)", -10.0, False),
        ("(10)%", -10.0, True),
        ("(10) %", -10.0, True),
        ("(10%)", -10.0, True),
        ("(-10)", -10.0, False),
        ("(-10)%", -10.0, True),
        ("(+10)", 10.0, False),
        ("$(10)", -10.0, False),
        ("($1,250.5m)", -1250.5, False),
        ("(3.2)x", -3.2, False),
        ("(0)", 0.0, False),
        ("21.7% (IRR)", 21.7, True),
        ("(approx) 10", 10.0, False),
    ],
)
def test_parse_number_accounting_negatives_and_parentheses(raw, expected_val, expected_pct):
    val, pct = numeric.parse_number(raw)
    assert val == pytest.approx(expected_val)
    assert pct is expected_pct


def test_check_value_gives_format_hint_for_percent_in_fraction_field():
    res = numeric.check_value("21.7%", 0.217, "fraction", 0.01, 0.0)
    assert res["status"] == "format"
    assert "fraction" in res["message"]
    assert "0.217" in res["message"]

    # Wrong percent value is still incorrect (not format)
    assert numeric.check_value("50%", 0.217, "fraction", 0.01, 0.0)["status"] == "incorrect"
    # Bare 21.7 without % sign is incorrect (not format)
    assert numeric.check_value("21.7", 0.217, "fraction", 0.01, 0.0)["status"] == "incorrect"
    # Proper fraction is correct
    assert numeric.check_value("0.217", 0.217, "fraction", 0.01, 0.0)["status"] == "correct"


# ---------------------------------------------------------------- assignments


def test_learner_solution_substitutes_backticked_single_word_names_sci_notation_and_percent():
    spec = AssignmentSpec(
        title="Formatting test",
        level="apply",
        task="Compute values.",
        why_it_matters="Checks formatting.",
        estimated_minutes=5,
        materials=[],
        data=[
            DataItem(name="tiny", label="Tiny", value=1e-8, unit="m"),
            DataItem(name="zero_val", label="Zero", value=0.0, unit="m"),
        ],
        steps=[
            Step(name="moic", label="MOIC", expr="2.62", unit="x"),
            Step(name="irr", label="IRR", expr="0.214", unit="fraction"),
            Step(name="margin_pct", label="Margin", expr="21.4", unit="%"),
            Step(name="neg_tiny", label="Neg tiny", expr="-2.5e-6", unit=""),
        ],
        provided_files=[],
        numeric_fields=[
            NumericField(id="f1", label="MOIC", unit="x", expected_expr="moic", rel_tol=0.01, abs_tol=0.0, weight=1.0, critical=True),
        ],
        text_prompt="",
        text_required=False,
        uploads=[],
        rubric=[],
        reference_solution=(
            "The bare word moic stays, while `moic` and `irr` become values. "
            "Margin is margin_pct % (or `margin_pct`%). "
            "Tiny is `tiny`, neg is neg_tiny, and zero is zero_val."
        ),
        hints=[],
    )
    rendered = learner_solution(spec)
    assert "The bare word moic stays, while 2.62x and 21.4% become values." in rendered
    assert "Margin is 21.4% (or 21.4%)." in rendered
    assert "Tiny is 1e-08 m, neg is -2.5e-06, and zero is 0 m." in rendered


def test_validate_spec_rejects_nonfinite_tolerances_and_invalid_upload_slots():
    # Non-finite abs_tol
    inf_field = LBO.numeric_fields[0].model_copy(update={"abs_tol": float("inf")})
    inf_spec = LBO.model_copy(update={"numeric_fields": [inf_field, *LBO.numeric_fields[1:]]})
    assert any("abs_tol" in p for p in validate_spec(inf_spec))

    nan_field = LBO.numeric_fields[0].model_copy(update={"abs_tol": float("nan")})
    nan_spec = LBO.model_copy(update={"numeric_fields": [nan_field, *LBO.numeric_fields[1:]]})
    assert any("abs_tol" in p for p in validate_spec(nan_spec))

    # Empty upload kinds
    empty_kinds = LBO.model_copy(
        update={"uploads": [UploadSlot(id="u1", label="Upload", kinds=[], required=True, max_files=1)]}
    )
    assert any("kinds must not be empty" in p for p in validate_spec(empty_kinds))

    # max_files < 1
    zero_files = LBO.model_copy(
        update={"uploads": [UploadSlot(id="u1", label="Upload", kinds=["image"], required=True, max_files=0)]}
    )
    assert any("max_files must be >= 1" in p for p in validate_spec(zero_files))


def test_make_spec_writes_json_atomically_via_os_replace(tmp_path, monkeypatch):
    rubric_only = LBO.model_copy(update={"data": [], "steps": [], "numeric_fields": []})

    async def fake_structured(*, schema, **_):
        return schema.model_validate(rubric_only.model_dump())

    replaced: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def tracking_replace(src, dst):
        replaced.append((Path(src), Path(dst)))
        return real_replace(src, dst)

    monkeypatch.setattr("edu.llm.structured", fake_structured)
    monkeypatch.setattr(assignments.os, "replace", tracking_replace)

    context = {
        "node": {"id": 1, "title": "T", "summary": "S", "difficulty": 1},
        "lesson_kind": "concept",
        "tier": "basics",
        "path": [{"id": 1, "title": "Root", "summary": ""}],
        "learner_context": [],
        "request": "",
    }
    plan = {"title": "P", "learning_goals": ["G"], "misconceptions": [], "final_question": {"question": "Q?"}}
    stem = tmp_path / "nested" / "spec"
    spec = asyncio.run(assignments.make_spec(context, plan, "apply", stem))
    assert spec == rubric_only
    assert len(replaced) == 5
    assert {dst.name for _, dst in replaced} == {"spec.draft.json", "spec.problems.json", "spec.blind.json", "spec.json"}
    assert all(src.name.endswith(".tmp") for src, _ in replaced)
    assert not list((tmp_path / "nested").glob("*.tmp"))
    assert json.loads((tmp_path / "nested" / "spec.json").read_text())["title"] == rubric_only.title
