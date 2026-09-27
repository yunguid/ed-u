"""edu.pipeline stages that need no model: the planner's context, the scene brief, narration timing files, assembly
and answer keys, plan-stage resume, and the repair loop's stop rules."""

import asyncio
import hashlib
import json
import logging
import re
import subprocess
import wave

import pytest

from edu import config, llm, pipeline, store, tts
from edu.render import runner
from edu.schemas import (
    Beat,
    Checkpoint,
    ColorRole,
    Criterion,
    FinalQuestion,
    FrameIssue,
    FrameReview,
    LessonPlan,
    Option,
    PlanCritique,
    SceneCode,
    ScenePlan,
)


SENTENCES = {"s1b1": ["Narration s1 1."], "s1b2": ["Narration s1 2."],
             "s2b1": ["Narration s2 1.", "Then a second sentence."], "s2b2": ["Narration s2 2."]}
# where each sentence starts and stops in its beat's audio (seconds), as edu.narration writes them
SPOKEN = {"s1b1": [(0.03, 0.9)], "s1b2": [(0.03, 1.2)], "s2b1": [(0.03, 0.3), (0.65, 0.8)], "s2b2": [(0.03, 0.7)]}


def _timing(plan: LessonPlan) -> dict[str, dict]:
    """_tts_stage's return value for the plan: {beat_id: {"duration", "sentences": [{"start", "end", "text"}]}}."""
    return {
        b.id: {"duration": SPOKEN[b.id][-1][1] + 0.6,
               "sentences": [{"start": a, "end": e, "text": s} for (a, e), s in zip(SPOKEN[b.id], b.sentences)]}
        for scene in plan.scenes for b in scene.beats
    }


def _plan() -> LessonPlan:
    def cp(cid, kind, after, correct):
        return Checkpoint(
            id=cid, kind=kind, after_beat=after, question=f"q {cid}", rewatch_scene="s1",
            options=[Option(text=f"{cid} opt{i}", correct=i == correct, feedback=f"{cid} fb{i}") for i in range(3)],
        )

    return LessonPlan(
        title="Delaunay", hook="Which triangles?", learning_goals=["g1"], misconceptions=["m1"],
        color_roles=[ColorRole(symbol="seeds", color="YELLOW", meaning="seed points")],
        shared_setup="Seeds: A=(-3, 1), B=(0, 2), C=(3, 1), D=(0, 0).",
        scenes=[
            ScenePlan(id=s, title=f"scene {s}", goal="goal",
                      beats=[Beat(id=f"{s}b{i}", sentences=SENTENCES[f"{s}b{i}"], diagram="math", visual="v")
                             for i in (1, 2)])
            for s in ("s1", "s2")
        ],
        checkpoints=[cp("c1", "prediction", "s1b1", 2), cp("c2", "check", "s2b2", 1), cp("c3", "check", "s2b1", 0)],
        final_question=FinalQuestion(
            question="Why?", reference_answer="Because.",
            criteria=[Criterion(id="k1", kind="required", description="d", weight=1, critical=True)],
        ),
        sources=["https://example.org"],
    )


def _segment(path, video_s: float, audio_s: float) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s=320x180:r=60:d={video_s}",
         "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={audio_s}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
        check=True,
    )


@pytest.fixture
def lesson(tmp_path):
    lesson_dir = config.LESSONS_DIR / "L1"
    plan = _plan()
    lesson_dir.mkdir(parents=True)
    (lesson_dir / "context.json").write_text(json.dumps({"node": {"id": 7, "title": "Delaunay"}}))
    (lesson_dir / "plan.json").write_text(plan.model_dump_json())
    for sid, video_s, beats in (("s1", 3.0, [(0, 1.2), (1.2, 3.0)]), ("s2", 2.0, [(0, 0.9), (0.9, 2.0)])):
        sdir = lesson_dir / "scenes" / sid
        sdir.mkdir(parents=True)
        _segment(sdir / "render.mp4", video_s, video_s - 0.6)
        timings = {"beats": [{"id": f"{sid}b{i + 1}", "start": s, "end": e} for i, (s, e) in enumerate(beats)],
                   "duration": video_s}
        (sdir / "timings.json").write_text(json.dumps(timings))
        spoken = [{"id": f"{sid}b{i + 1}", "sentences": [{"start": a, "end": e} for a, e in SPOKEN[f"{sid}b{i + 1}"]]}
                  for i in range(len(beats))]
        (sdir / "beats.json").write_text(json.dumps({"fps": 60, "beats": spoken}))
    return lesson_dir, plan


def test_assemble_times_checkpoints_on_the_joined_video_and_keeps_keys_out_of_the_manifest(lesson):
    lesson_dir, plan = lesson
    events = []
    asyncio.run(pipeline._assemble(lesson_dir, "L1", plan, {"node": {"id": 7}}, lambda *a, **k: events.append(a)))

    manifest = json.loads((lesson_dir / "manifest.json").read_text())
    assert manifest["node_id"] == 7 and manifest["video"] == "/media/lessons/L1/lesson.mp4"
    assert [(s["id"], s["start"], s["end"]) for s in manifest["scenes"]] == [("s1", 0.0, 3.0), ("s2", 3.0, 5.0)]
    assert manifest["duration"] == pytest.approx(5.0, abs=0.02)
    times = {c["id"]: c["time"] for c in manifest["checkpoints"]}
    assert times == {"c1": 1.2, "c3": 3.9, "c2": 5.0}
    assert [c["id"] for c in manifest["checkpoints"]] == ["c1", "c3", "c2"]
    text = json.dumps(manifest)
    assert "fb" not in text and "correct" not in text and "Because." not in text

    key = json.loads((lesson_dir / "answer_key.json").read_text())
    for cp in plan.checkpoints:
        shown = next(c for c in manifest["checkpoints"] if c["id"] == cp.id)["options"]
        entry = key[cp.id]
        right = next(o for o in cp.options if o.correct)
        assert shown[entry["correct_choice"]] == right.text
        assert entry["feedback"] == [next(o.feedback for o in cp.options if o.text == t) for t in shown]
        assert entry["kind"] == cp.kind

    cues = (lesson_dir / "captions.vtt").read_text()
    assert cues.startswith("WEBVTT") and cues.count(" --> ") == 5
    # one cue per sentence, from its first word to the next sentence's first word (or the beat's end)
    assert "00:00:03.030 --> 00:00:03.650\nNarration s2 1." in cues
    assert "00:00:03.650 --> 00:00:03.900\nThen a second sentence." in cues
    assert "00:00:03.930 --> 00:00:05.000\nNarration s2 2." in cues


def test_every_scene_brief_carries_the_shared_setup():
    plan = _plan()
    for scene in plan.scenes:
        assert plan.shared_setup in pipeline._brief(plan, scene, _timing(plan), "S")


def test_brief_lists_each_sentence_with_its_time_in_the_beat_and_the_diagram_kind():
    plan = _plan()
    brief = pipeline._brief(plan, plan.scenes[1], _timing(plan), "S2Scene")
    # the same layout as the examples in scene.md (tests/test_ai_scene_prompt.py parses those with these patterns)
    assert re.findall(r"^(s\d+b\d+) \(d = ([\d.]+) s, diagram: (\w+)\)$", brief, re.M) == [
        ("s2b1", "1.40", "math"), ("s2b2", "1.30", "math")]
    assert re.findall(r"^  sentence (\d+) \[([\d.]+) to ([\d.]+) s\]: (.*)$", brief, re.M) == [
        ("1", "0.03", "0.30", "Narration s2 1."), ("2", "0.65", "0.80", "Then a second sentence."),
        ("1", "0.03", "0.70", "Narration s2 2.")]


@pytest.fixture
def library(conn) -> dict[str, int]:
    """A small library made by one placement: 3D Printing > Filament > {Nozzle temperature, Drying filament}, plus a
    Heat subject that Nozzle temperature builds on. Returns the node ids by key."""
    placement = store.start_placement(conn, 1, "topic", "I'm learning 3D printing, I have a Bambu printer")
    return store.apply_ops(conn, 1, placement, [
        {"op": "create", "key": "print", "parent": None, "title": "3D Printing", "summary": "Objects built in layers.",
         "difficulty": 1, "learner_context": "owns a Bambu Lab P1S printer"},
        {"op": "create", "key": "filament", "parent": "print", "title": "Filament", "summary": "The plastic it melts.",
         "difficulty": 2},
        {"op": "create", "key": "nozzle", "parent": "filament", "title": "Nozzle temperature",
         "summary": "How hot each plastic must be.", "difficulty": 3},
        {"op": "create", "key": "drying", "parent": "filament", "title": "Drying filament", "summary": "Water ruins it.",
         "difficulty": 2},
        {"op": "create", "key": "heat", "parent": None, "title": "Heat", "summary": "Energy that flows.",
         "difficulty": 1},
        {"op": "link", "src": "nozzle", "dst": "heat", "kind": "builds_on", "why": "melting needs heat"},
    ])["key_to_id"]


def test_context_text_renders_the_store_context_of_a_concept(conn, library):
    context = store.lesson_context(conn, 1, library["nozzle"])
    text = pipeline._context_text(context)
    assert text.splitlines()[:6] == [
        "Node to teach: Nozzle temperature",
        f"Lesson kind: {pipeline.LESSON_KINDS['concept']}",
        "Tier: intermediate",
        "Node difficulty: 3 of 4",
        "Where it sits: 3D Printing > Filament > Nozzle temperature",
        "Summary: How hot each plastic must be.",
    ]
    assert "situation (nearest topic first):\n- owns a Bambu Lab P1S printer\n" in text
    assert "adding this part of the library: I'm learning 3D printing, I have a Bambu printer" in text
    assert "Builds on:\n- [not yet learned] Heat: Energy that flows.\n" in text
    assert text.endswith("do not teach them here):\n- Drying filament")
    assert "Child topics" not in text

    context["builds_on"][0]["stage"] = "practiced"
    assert "- [LEARNED] Heat: Energy that flows." in pipeline._context_text(context)

    store.create_lesson(conn, 1, "L-heat", library["heat"])  # opened, not passed: the planner must not assume it
    context = store.lesson_context(conn, 1, library["nozzle"])
    assert context["builds_on"][0]["stage"] == "started"
    assert "- [not yet learned] Heat: Energy that flows." in pipeline._context_text(context)


def test_context_text_of_a_hand_made_node_has_no_learner_sections(conn):
    node = store.create_node(conn, 1, "Soldering", summary="Joining metal with melted alloy.")
    assert pipeline._context_text(store.lesson_context(conn, 1, node)) == "\n".join([
        "Node to teach: Soldering",
        f"Lesson kind: {pipeline.LESSON_KINDS['concept']}",
        "Tier: basics",
        "Node difficulty: 2 of 4",
        "Where it sits: Soldering",
        "Summary: Joining metal with melted alloy.",
        "",
        "Builds on:",
        "- (nothing yet)",
        "",
        "Sibling topics (their own lessons; do not teach them here):",
        "- (none)",
    ])


def test_context_text_of_an_overview_maps_its_children(conn, library):
    text = pipeline._context_text(store.lesson_context(conn, 1, library["filament"]))
    assert f"Lesson kind: {pipeline.LESSON_KINDS['overview']}" in text and "Tier: basics" in text
    assert ("Child topics (each has its own lesson; this overview maps them):\n"
            "- Nozzle temperature: How hot each plastic must be.\n- Drying filament: Water ruins it.\n") in text
    assert "Builds on:\n- (nothing yet)" in text and text.endswith("do not teach them here):\n- (none)")


def test_tts_stage_writes_sentence_times_into_beats_json_and_resumes_without_synthesis(tmp_path, monkeypatch):
    calls = []

    async def fake_synthesize(text: str, out_wav) -> float:
        calls.append(text)
        speech = [0] * 4800 + [8000, -8000] * (9600 * len(text.split())) + [0] * 4800  # 0.1 s edges, 0.4 s a word
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
            w.writeframes(b"".join(s.to_bytes(2, "little", signed=True) for s in speech))
        return len(speech) / 48000

    monkeypatch.setattr(tts, "synthesize", fake_synthesize)
    plan = _plan()
    timing = asyncio.run(pipeline._tts_stage(tmp_path, plan, lambda *a: None))
    assert len(calls) == 5
    saved = json.loads((tmp_path / "audio" / "narration.json").read_text())
    assert saved["beats"] == timing and saved["stats"]["words"] == 16
    for scene in plan.scenes:
        spec = json.loads((tmp_path / "scenes" / scene.id / "beats.json").read_text())
        assert [b["id"] for b in spec["beats"]] == [b.id for b in scene.beats]
        for b in spec["beats"]:
            assert b["duration"] == timing[b["id"]]["duration"]
            assert b["sentences"] == [{"start": c["start"], "end": c["end"]} for c in timing[b["id"]]["sentences"]]
            assert (tmp_path / "scenes" / scene.id / b["audio"]).resolve() == (tmp_path / "audio" / f"{b['id']}.wav")
    assert len(timing["s2b1"]["sentences"]) == 2

    assert asyncio.run(pipeline._tts_stage(tmp_path, plan, lambda *a: None)) == timing and len(calls) == 5


def test_option_order_is_deterministic_and_varies():
    assert pipeline.option_order("L1", "c1", 3) == pipeline.option_order("L1", "c1", 3)
    orders = {tuple(pipeline.option_order("L1", f"c{i}", 3)) for i in range(30)}
    assert len(orders) > 3 and all(sorted(o) == [0, 1, 2] for o in orders)


def test_plan_stage_resumes_from_saved_draft_and_critique(tmp_path, monkeypatch, conn, library):
    async def forbidden(**kwargs):
        raise AssertionError(f"unexpected LLM call {kwargs['label']}")

    monkeypatch.setattr(llm, "structured", forbidden)
    plan = _plan()
    (tmp_path / "plan.draft.json").write_text(plan.model_dump_json())
    (tmp_path / "critique.json").write_text(PlanCritique(issues=[]).model_dump_json())
    context = store.lesson_context(conn, 1, library["nozzle"])
    result = asyncio.run(pipeline._plan_stage(tmp_path, "L1", context, lambda *a: None))
    assert result == plan
    assert LessonPlan.model_validate_json((tmp_path / "plan.json").read_text()) == plan


def test_structure_problems_catch_ids_the_pipeline_uses_as_paths():
    plan = _plan()
    plan.scenes[0].id = "scene-1"
    plan.scenes[1].beats[0].id = "s2/b1"
    problems = " | ".join(pipeline._structure_problems(plan))
    assert "scene id 'scene-1'" in problems and "beat id 's2/b1'" in problems


def test_repair_loop_stops_when_the_same_error_repeats(tmp_path, monkeypatch):
    plan = _plan()
    calls = []

    async def fake_structured(**kwargs):
        calls.append(kwargs["label"])
        return SceneCode(code="from edscene import *\nclass S1Scene(EdScene):\n    pass\n", notes="")

    monkeypatch.setattr(llm, "structured", fake_structured)
    builder = pipeline._SceneBuilder(tmp_path, "L1", plan, plan.scenes[0], _timing(plan), "sys",
                                     lambda *a: None)
    builder.dir.mkdir(parents=True)
    with pytest.raises(pipeline.LessonError, match="failed after 3 attempts, last at static"):
        asyncio.run(builder.run())
    assert calls == ["codegen", "repair", "repair"]
    attempts = json.loads((builder.dir / "attempts.json").read_text())
    assert [(a["attempt"], a["stage"], a["error_category"]) for a in attempts] == [
        (1, "codegen", None), (1, "static", "static"), (2, "static", "static"), (3, "static", "static"),
    ]
    assert (builder.dir / "scene.v3.py").exists() and not (builder.dir / "scene.v4.py").exists()


def test_repair_loop_gives_up_after_max_repairs_when_errors_differ(tmp_path, monkeypatch):
    plan = _plan()
    code = ('from edscene import *\nclass S1Scene(EdScene):\n    def construct(self):\n'
            '        with self.beat("s1b1") as d:\n            pass\n        with self.beat("s1b2") as d:\n            pass\n')
    categories = iter(["python", "latex", "python", "latex", "python", "latex"])
    calls = []

    async def fake_structured(**kwargs):
        calls.append(kwargs["label"])
        return SceneCode(code=code, notes="")

    async def fake_probe(scene_dir, scene_class):
        return runner.ProbeResult(ok=False, error={"category": next(categories), "tail": "Traceback"}, issues=[],
                                  beats=[], duration=0.0)

    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setattr(runner, "run_probe", fake_probe)
    builder = pipeline._SceneBuilder(tmp_path, "L1", plan, plan.scenes[0], _timing(plan), "sys",
                                     lambda *a: None)
    builder.dir.mkdir(parents=True)
    with pytest.raises(pipeline.LessonError, match=f"failed after {pipeline.MAX_REPAIRS + 1} attempts"):
        asyncio.run(builder.run())
    assert calls == ["codegen"] + ["repair"] * pipeline.MAX_REPAIRS


CODE = ('from edscene import *\nclass S1Scene(EdScene):\n    def construct(self):\n'
        '        with self.beat("s1b1") as d:\n            pass\n        with self.beat("s1b2") as d:\n            pass\n')
TIMINGS = {"beats": [{"id": "s1b1", "start": 0.0, "end": 1.2}, {"id": "s1b2", "start": 1.2, "end": 3.0}], "duration": 3.0}


def _scene_state(tmp_path, versions: list[str], attempts: list[tuple]) -> pipeline._SceneBuilder:
    """A scene directory as a killed job left it: saved code versions and the attempts recorded so far."""
    plan = _plan()
    sdir = tmp_path / "scenes" / "s1"
    sdir.mkdir(parents=True)
    for n, code in enumerate(versions, 1):
        (sdir / f"scene.v{n}.py").write_text(code)
    (sdir / "scene.py").write_text(versions[-1])
    (sdir / "attempts.json").write_text(json.dumps([
        {"attempt": a, "stage": stage, "error_category": cat, "error_tail": tail, "issues": []}
        for a, stage, cat, tail in attempts
    ]))
    return pipeline._SceneBuilder(tmp_path, "L1", plan, plan.scenes[0], _timing(plan), "sys",
                                  lambda *a: None)


def test_resume_checks_the_saved_repair_without_new_codegen(tmp_path, monkeypatch):
    v2 = CODE + "# v2\n"
    builder = _scene_state(tmp_path, [CODE, v2], [(1, "codegen", None, ""), (1, "probe", "python", "NameError")])
    calls, probed = [], []

    async def fake_structured(**kwargs):
        calls.append(kwargs["label"])
        return FrameReview(issues=[])

    async def fake_probe(scene_dir, scene_class):
        probed.append((scene_dir / "scene.py").read_text())
        return runner.ProbeResult(ok=True, error=None, issues=[], beats=[], duration=3.0)

    async def fake_render(scene_dir, scene_class, quality):
        _segment(scene_dir / "render.mp4", 3.0, 2.4)
        (scene_dir / "timings.json").write_text(json.dumps(TIMINGS))

    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setattr(runner, "run_probe", fake_probe)
    monkeypatch.setattr(runner, "render", fake_render)
    asyncio.run(builder.run())
    assert calls == ["frame_qa"] and probed == [v2]
    assert builder.done()


def test_resume_after_a_recorded_failure_repairs_it_instead_of_probing_it_again(tmp_path, monkeypatch):
    builder = _scene_state(tmp_path, [CODE], [(1, "codegen", None, ""), (1, "probe", "python", "NameError: foo")])
    prompts, probed = [], []

    async def fake_structured(**kwargs):
        prompts.append((kwargs["label"], kwargs["prompt"]))
        return SceneCode(code=CODE + f"# v{len(prompts) + 1}\n", notes="")

    async def fake_probe(scene_dir, scene_class):
        probed.append((scene_dir / "scene.py").read_text())
        return runner.ProbeResult(ok=False, error={"category": "python", "tail": "Traceback"}, issues=[], beats=[],
                                  duration=0.0)

    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setattr(runner, "run_probe", fake_probe)
    with pytest.raises(pipeline.LessonError, match="failed after 3 attempts"):
        asyncio.run(builder.run())
    assert [label for label, _ in prompts] == ["repair", "repair"]
    assert "NameError: foo" in prompts[0][1]
    assert probed == [CODE + "# v2\n", CODE + "# v3\n"]
    attempts = json.loads((builder.dir / "attempts.json").read_text())
    assert [(a["attempt"], a["stage"], a["error_category"]) for a in attempts] == [
        (1, "codegen", None), (1, "probe", "python"), (2, "probe", "python"), (3, "probe", "python"),
    ]


@pytest.mark.parametrize("failure", ["probe", "repair_call"])
def test_failed_frame_qa_repair_keeps_the_earlier_render(tmp_path, monkeypatch, caplog, failure):
    builder = _scene_state(tmp_path, [CODE], [(1, "codegen", None, ""), (1, "render", None, "")])
    _segment(builder.dir / "render.mp4", 3.0, 2.4)
    (builder.dir / "timings.json").write_text(json.dumps(TIMINGS))
    before = {name: hashlib.sha256((builder.dir / name).read_bytes()).hexdigest()
              for name in ("scene.py", "render.mp4", "timings.json")}

    async def fake_structured(**kwargs):
        if kwargs["label"] == "frame_qa":
            return FrameReview(issues=[FrameIssue(beat_id="s1b1", severity="must_fix", problem="p", fix="f")])
        if failure == "repair_call":
            raise llm.LLMError("timeout", "qa_repair: no result within 900 s")
        return SceneCode(code=CODE + "# repaired\n", notes="")

    async def fake_probe(scene_dir, scene_class):
        return runner.ProbeResult(ok=False, error={"category": "latex", "tail": "LaTeX Error"}, issues=[], beats=[],
                                  duration=0.0)

    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setattr(runner, "run_probe", fake_probe)
    with caplog.at_level(logging.ERROR, logger="edu.pipeline"):
        asyncio.run(builder.run())
    after = {name: hashlib.sha256((builder.dir / name).read_bytes()).hexdigest() for name in before}
    assert after == before
    assert not list(builder.dir.glob("*.preqa"))
    assert builder.done() and sorted(p.name for p in (builder.dir / "frames").iterdir()) == ["s1b1.png", "s1b2.png"]
    assert json.loads((builder.dir / "attempts.json").read_text())[-1]["stage"] == "frame_qa_revert"
    assert any(r.levelno == logging.ERROR and "frame-QA repair failed" in r.getMessage() for r in caplog.records)
