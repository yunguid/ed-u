"""Lesson generation: plan -> critique -> revise -> TTS -> per-scene code, probe, render and frame QA -> assemble.
A concept lesson also gets its Apply task (the `assignment` stage), written alongside TTS and the scenes.

Every stage is idempotent: it skips when its outputs already exist, so a retried job resumes where it stopped.
"""

import ast
import asyncio
import hashlib
import json
import logging
import os
import random
import re
import shutil
from collections.abc import Callable
from pathlib import Path

from edu import assignments, config, llm, narration
from edu.render import media, runner, static_check
from edu.schemas import (
    AnswerKeyEntry,
    Checkpoint,
    FrameReview,
    LessonPlan,
    PlanCritique,
    SceneCode,
    ScenePlan,
    validate_plan,
)

log = logging.getLogger(__name__)

PROMPTS = Path(__file__).parent / "prompts"
MAX_REPAIRS = 4
FPS = runner.QUALITIES[config.RENDER_QUALITY][2]

_PLAN_SYSTEM = (PROMPTS / "plan.md").read_text()
_CRITIQUE_SYSTEM = (PROMPTS / "critique.md").read_text()
_REPAIR_RULES = (PROMPTS / "repair.md").read_text()
_FRAME_QA_SYSTEM = (PROMPTS / "frame_qa.md").read_text()


class LessonError(Exception):
    """The lesson cannot be generated; the message is the reason stored for the user."""


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


def _read_json(path: Path):
    return json.loads(path.read_text())


LESSON_KINDS = {
    "concept": "concept (one idea): 5 to 8 minutes, 3 to 5 scenes, 650 to 1050 words of narration",
    "overview": "overview (a map of its child topics): 2 to 4 minutes, 2 or 3 scenes, 280 to 520 words of narration",
}


LEARNED_STAGES = ("learned", "practiced", "mastered")


def _context_text(context: dict) -> str:
    """The planner's view of context.json (edu.store.lesson_context)."""
    node = context["node"]
    lines = [
        f"Node to teach: {node['title']}",
        f"Lesson kind: {LESSON_KINDS[context['lesson_kind']]}",
        f"Tier: {context['tier']}",
        f"Node difficulty: {node['difficulty']} of 4",
        f"Where it sits: {' > '.join([*(p['title'] for p in context['path']), node['title']])}",
        f"Summary: {node['summary'] or '(none)'}",
    ]
    if context["learner_context"]:
        lines += ["", "What the learner has told us about their own situation (nearest topic first):"]
        lines += [f"- {c}" for c in context["learner_context"]]
    if context["request"]:
        lines += ["", f"The learner's words when adding this part of the library: {context['request']}"]
    lines += ["", "Builds on:"]
    for a in context["builds_on"]:
        status = "LEARNED" if a["stage"] in LEARNED_STAGES else "not yet learned"
        lines.append(f"- [{status}] {a['title']}: {a['summary'] or ''}")
    if not context["builds_on"]:
        lines.append("- (nothing yet)")
    if context["lesson_kind"] == "overview":
        lines += ["", "Child topics (each has its own lesson; this overview maps them):"]
        lines += [f"- {c['title']}: {c['summary'] or ''}" for c in context["children"]]
    lines += ["", "Sibling topics (their own lessons; do not teach them here):"]
    lines += [f"- {s['title']}" for s in context["siblings"]] or ["- (none)"]
    return "\n".join(lines)


def _structure_problems(plan: LessonPlan) -> list[str]:
    problems = validate_plan(plan)
    for s in plan.scenes:
        if not re.fullmatch(r"s\d+", s.id):
            problems.append(f"scene id {s.id!r} must look like s1, s2, ...")
        if not s.beats:
            problems.append(f"scene {s.id} has no beats")
        for b in s.beats:
            if not re.fullmatch(rf"{re.escape(s.id)}b\d+", b.id):
                problems.append(f"beat id {b.id!r} in scene {s.id} must look like {s.id}b1, {s.id}b2, ...")
            if not b.narration.strip():
                problems.append(f"beat {b.id} has empty narration")
    if not any(c.kind == "required" and c.weight > 0 for c in plan.final_question.criteria):
        problems.append("final_question needs at least one required criterion with a positive weight")
    return problems


async def _fixed_structure(plan: LessonPlan, prompt: str, label: str, lesson_id: str) -> LessonPlan:
    problems = _structure_problems(plan)
    if not problems:
        return plan
    fix_prompt = (
        f"{prompt}\n\nYour plan:\n{plan.model_dump_json(indent=1)}\n\nIt has these structural problems. Return "
        "the full corrected plan, changing only what is needed to fix them:\n- " + "\n- ".join(problems)
    )
    plan = await llm.structured(
        label=label, system=_PLAN_SYSTEM, prompt=fix_prompt, schema=LessonPlan, effort="medium", lesson_id=lesson_id
    )
    problems = _structure_problems(plan)
    if problems:
        raise LessonError("the lesson plan is structurally invalid: " + "; ".join(problems))
    return plan


async def _plan_stage(lesson_dir: Path, lesson_id: str, context: dict, ev: Callable) -> LessonPlan:
    final = lesson_dir / "plan.json"
    if final.exists():
        return LessonPlan.model_validate_json(final.read_text())
    context_text = _context_text(context)
    plan_prompt = f"{context_text}\n\nPlan the lesson for this node."
    draft = lesson_dir / "plan.draft.json"
    if draft.exists():
        plan = LessonPlan.model_validate_json(draft.read_text())
    else:
        ev("plan", "start", "Researching and planning the lesson")
        plan = await llm.structured(
            label="plan", system=_PLAN_SYSTEM, prompt=plan_prompt, schema=LessonPlan, effort="high", web=True,
            lesson_id=lesson_id,
        )
        plan = await _fixed_structure(plan, plan_prompt, "plan_fix", lesson_id)
        _write_json(draft, plan.model_dump())
        n_beats = sum(len(s.beats) for s in plan.scenes)
        ev("plan", "done", f"{len(plan.scenes)} scenes, {n_beats} beats, {len(plan.checkpoints)} checkpoints")

    critique_path = lesson_dir / "critique.json"
    if critique_path.exists():
        critique = PlanCritique.model_validate_json(critique_path.read_text())
    else:
        ev("critique", "start", "Fact-checking the plan and testing its questions")
        critique = await llm.structured(
            label="critique", system=_CRITIQUE_SYSTEM,
            prompt=f"{context_text}\n\nThe lesson plan to review:\n{plan.model_dump_json(indent=1)}",
            schema=PlanCritique, effort="high", web=True, lesson_id=lesson_id,
        )
        _write_json(critique_path, critique.model_dump())
    must_fix = [i for i in critique.issues if i.severity == "must_fix"]
    ev("critique", "done", f"{len(must_fix)} must-fix and {len(critique.issues) - len(must_fix)} optional issues")

    if must_fix:
        ev("revise", "start", f"Revising the plan for {len(must_fix)} issues")
        issues = "\n".join(f"- [{i.severity}] {i.where}: {i.problem} Fix: {i.fix}" for i in critique.issues)
        revise_prompt = (
            f"{plan_prompt}\n\nYour draft plan:\n{plan.model_dump_json(indent=1)}\n\nA reviewer found these "
            "issues. Fix every must_fix issue; apply a nice_to_have one only when it clearly improves the lesson. "
            "Keep everything else as it is, and keep ids stable where you can. Return the full revised plan.\n"
            f"{issues}"
        )
        plan = await llm.structured(
            label="revise", system=_PLAN_SYSTEM, prompt=revise_prompt, schema=LessonPlan, effort="medium", web=True,
            lesson_id=lesson_id,
        )
        plan = await _fixed_structure(plan, revise_prompt, "revise_fix", lesson_id)
        ev("revise", "done", "Plan revised")
    _write_json(final, plan.model_dump())
    return plan


async def _tts_stage(lesson_dir: Path, plan: LessonPlan, ev: Callable) -> dict[str, dict]:
    """Narrate every beat one sentence at a time; write each scene's beats.json and audio/narration.json.
    Returns {beat_id: {"duration", "sentences": [{"start", "end", "text"}]}}."""
    audio_dir = lesson_dir / "audio"
    done = audio_dir / "narration.json"
    if done.exists():
        return _read_json(done)["beats"]
    beats = [(b.id, b.sentences) for s in plan.scenes for b in s.beats]
    ev("tts", "start", f"Narrating {sum(len(s) for _, s in beats)} sentences in {len(beats)} beats")
    timing, stats = await narration.narrate(beats, audio_dir)
    for scene in plan.scenes:
        _write_json(lesson_dir / "scenes" / scene.id / "beats.json", {
            "fps": FPS,
            "beats": [
                {"id": b.id, "audio": f"../../audio/{b.id}.wav", "duration": timing[b.id]["duration"],
                 "sentences": [{"start": c["start"], "end": c["end"]} for c in timing[b.id]["sentences"]]}
                for b in scene.beats
            ],
        })
    _write_json(done, {"stats": stats, "beats": timing})
    ev("tts", "done", f"{stats['narration_s']:.0f} s of narration at {stats['narration_wpm']:.0f} words per minute")
    return timing


def scene_system() -> str:
    """The codegen system prompt: scene.md with edscene's module docstring pasted in as the API card."""
    doc = ast.get_docstring(ast.parse((runner.HERE / "edscene.py").read_text()))
    return (PROMPTS / "scene.md").read_text().replace("<<EDSCENE_API>>", doc)


def _brief(plan: LessonPlan, scene: ScenePlan, timing: dict[str, dict], scene_class: str) -> str:
    i = plan.scenes.index(scene)
    pauses: dict[str, Checkpoint] = {c.after_beat: c for c in plan.checkpoints}
    lines = [
        f"Class name: {scene_class}",
        f"Lesson: {plan.title}",
        f"Scene {i + 1} of {len(plan.scenes)} ({scene.id}): {scene.title}",
        f"Scene goal: {scene.goal}",
    ]
    if i > 0:
        lines.append(f"Previous scene: {plan.scenes[i - 1].title}: {plan.scenes[i - 1].goal}")
    if i + 1 < len(plan.scenes):
        lines.append(f"Next scene: {plan.scenes[i + 1].title}: {plan.scenes[i + 1].goal}")
    if plan.shared_setup:
        lines += ["", "Shared setup (other scenes use these exact values too; never substitute your own):",
                  plan.shared_setup]
    lines += ["", "Color roles (use exactly these colors for these things):"]
    lines += [f"- {r.symbol}: {r.color} ({r.meaning})" for r in plan.color_roles]
    total = sum(timing[b.id]["duration"] for b in scene.beats)
    lines += ["", f"Beats, in order ({total:.1f} s of narration). Times are seconds from the start of the beat:"]
    for b in scene.beats:
        t = timing[b.id]
        lines += ["", f"{b.id} (d = {t['duration']:.2f} s, diagram: {b.diagram})"]
        lines += [f"  sentence {k} [{c['start']:.2f} to {c['end']:.2f} s]: {c['text']}"
                  for k, c in enumerate(t["sentences"], 1)]
        lines.append(f"  Visual: {b.visual}")
        cp = pauses.get(b.id)
        if cp and cp.kind == "prediction":
            lines.append(
                f"After this beat the video pauses for a prediction question: {cp.question} Keep the setup on "
                "screen and do not reveal the answer before the pause."
            )
        elif cp:
            lines.append(f"After this beat the video pauses for a question: {cp.question} Keep its picture on screen.")
    return "\n".join(lines)


class _SceneBuilder:
    """Codegen, static check, probe, repair, render and frame QA for one scene directory."""

    def __init__(self, lesson_dir: Path, lesson_id: str, plan: LessonPlan, scene: ScenePlan,
                 timing: dict[str, dict], system: str, ev: Callable):
        self.dir = lesson_dir / "scenes" / scene.id
        self.lesson_id = lesson_id
        self.scene = scene
        self.cls = f"{scene.id.upper()}Scene"
        self.beat_ids = [b.id for b in scene.beats]
        self.brief = _brief(plan, scene, timing, self.cls)
        self.system = system
        self.ev = lambda status, message: ev("scenes", status, message, scene.id)
        path = self.dir / "attempts.json"
        self.attempts: list[dict] = _read_json(path) if path.exists() else []

    def done(self) -> bool:
        return (self.dir / "qa.json").exists() and (self.dir / "render.mp4").exists()

    @property
    def version(self) -> int:
        return max((int(m[1]) for p in self.dir.glob("scene.v*.py") if (m := re.fullmatch(r"scene\.v(\d+)\.py", p.name))),
                   default=0)

    def _record(self, stage: str, category: str | None, tail: str = "", issues: list | None = None) -> None:
        self.attempts.append({"attempt": self.version, "stage": stage, "error_category": category,
                              "error_tail": tail[-4000:], "issues": issues or []})
        _write_json(self.dir / "attempts.json", self.attempts)

    def _since_codegen(self) -> list[dict]:
        starts = [i for i, a in enumerate(self.attempts) if a["stage"] == "codegen"]
        return self.attempts[starts[-1] + 1:] if starts else []

    def _stuck(self) -> bool:
        """The same error category three times in a row (it repeated twice after the first time)."""
        failures = [a["error_category"] for a in self._since_codegen() if a["stage"] != "frame_qa"]
        return len(failures) >= 3 and failures[-1] is not None and len(set(failures[-3:])) == 1

    def _repairs_used(self) -> int:
        codegens = [a["attempt"] for a in self.attempts if a["stage"] == "codegen"]
        return self.version - codegens[-1] if codegens else 0

    def _save(self, code: str) -> str:
        n = self.version + 1
        (self.dir / f"scene.v{n}.py").write_text(code)
        tmp = self.dir / "scene.py.tmp"
        tmp.write_text(code)
        os.replace(tmp, self.dir / "scene.py")
        return code

    async def run(self) -> None:
        if self.done():
            return
        if not ((self.dir / "render.mp4").exists() and (self.dir / "timings.json").exists()):
            if (self.dir / "scene.py").exists() and self._repairs_used() < MAX_REPAIRS and not self._stuck():
                code = (self.dir / "scene.py").read_text()
                last = self._since_codegen()[-1:]
                if (last and last[0]["attempt"] == self.version and last[0]["stage"] in ("static", "probe", "render")
                        and last[0]["error_category"] is not None):
                    code = await self._repair(code, last[0]["error_tail"], "repair")
            else:
                code = await self._codegen()
            await self._build(code, MAX_REPAIRS - self._repairs_used())
        await self._frame_qa()
        self.ev("done", "Scene rendered and reviewed")

    async def _codegen(self) -> str:
        self.ev("progress", "Writing the scene code")
        out = await llm.structured(
            label="codegen", system=self.system, prompt=f"{self.brief}\n\nWrite the scene.", schema=SceneCode,
            effort="high", lesson_id=self.lesson_id,
        )
        code = self._save(out.code)
        self._record("codegen", None)
        return code

    async def _repair(self, code: str, problem: str, label: str) -> str:
        out = await llm.structured(
            label=label, system=f"{self.system}\n\n{_REPAIR_RULES}",
            prompt=f"{self.brief}\n\nCurrent code:\n```python\n{code}\n```\n\nWhat went wrong:\n{problem}",
            schema=SceneCode, effort="high", lesson_id=self.lesson_id,
        )
        return self._save(out.code)

    async def _check(self, code: str) -> tuple[str, str, str, list] | None:
        """(stage, category, problem text for the repair prompt, issues) for the first failing check, else None."""
        problems = static_check.check(code, self.cls, self.beat_ids)
        if problems:
            return "static", "static", "The static check rejected the code:\n- " + "\n- ".join(problems), []
        self.ev("progress", f"Probing attempt {self.version}")
        probe = await runner.run_probe(self.dir, self.cls)
        if probe.ok:
            return None
        if probe.error:
            text = f"The dry run raised a {probe.error['category']} error. End of the output:\n{probe.error['tail']}"
            return "probe", probe.error["category"], text, probe.issues
        lines = [f"- [{i['severity']}] {i['beat_id']} {i['kind']}: {i['detail']}" for i in probe.issues]
        lines += [
            f"- [must_fix] {b['id']} overrun: its animations take {b['audio'] + b['overrun']:.2f} s but the narration "
            f"is {b['audio']:.2f} s; cut its run_times by at least {b['overrun']:.2f} s"
            for b in probe.beats if b["overrun"] > 0
        ]
        category = "layout" if any(i["severity"] == "must_fix" for i in probe.issues) else "overrun"
        return "probe", category, "The dry run found these problems; fix every must_fix:\n" + "\n".join(lines), probe.issues

    async def _build(self, code: str, repairs_allowed: int) -> None:
        """Check, probe and repair `code` until it renders to render.mp4; raise LessonError when out of attempts."""
        repairs = 0
        while True:
            failure = await self._check(code)
            if failure is None:
                self.ev("progress", f"Rendering attempt {self.version}")
                try:
                    await runner.render(self.dir, self.cls, quality=config.RENDER_QUALITY)
                except runner.RenderError as e:
                    failure = ("render", e.category, f"The render failed ({e.category}). End of the output:\n{e.tail}", [])
                else:
                    self._record("render", None)
                    return
            stage, category, text, issues = failure
            self._record(stage, category, text, issues)
            if repairs >= repairs_allowed or self._stuck():
                last = text.strip().splitlines()[-1] if text.strip() else category
                raise LessonError(
                    f"scene {self.scene.id} ({self.scene.title}) failed after {self.version} attempts, "
                    f"last at {stage} ({category}): {last[:300]}"
                )
            repairs += 1
            self.ev("progress", f"Repairing a {category} problem (attempt {self.version + 1})")
            code = await self._repair(code, text, "repair")

    async def _frames(self) -> list[Path]:
        timings = _read_json(self.dir / "timings.json")
        shots = [(b["id"], max(b["start"], b["end"] - 2 / FPS)) for b in timings["beats"]]
        return await asyncio.to_thread(media.extract_frames, self.dir / "render.mp4", shots, self.dir / "frames")

    async def _frame_qa(self) -> None:
        frames = await self._frames()
        self.ev("progress", "Reviewing the rendered frames")
        lines = [f"Scene: {self.scene.title}. Goal: {self.scene.goal}",
                 "The images are in beat order, one per beat, each taken at the end of its beat."]
        for n, b in enumerate(self.scene.beats, 1):
            lines += ["", f"Image {n}: beat {b.id}", f"Narration: {b.narration}", f"Diagram: {b.diagram}",
                      f"Intended picture: {b.visual}"]
        review = await llm.structured(
            label="frame_qa", system=_FRAME_QA_SYSTEM, prompt="\n".join(lines), schema=FrameReview, images=frames,
            effort="medium", lesson_id=self.lesson_id,
        )
        must = [i for i in review.issues if i.severity == "must_fix"]
        self._record("frame_qa", "frame_qa" if must else None, "", [i.model_dump() for i in review.issues])
        if must:
            await self._qa_repair(must)
        _write_json(self.dir / "qa.json", review.model_dump())

    async def _qa_repair(self, issues: list) -> None:
        """One repair round for the reviewer's must_fix issues; keeps the earlier render if the round fails."""
        kept = {name: self.dir / f"{name}.preqa" for name in ("scene.py", "render.mp4", "timings.json")}
        for name, backup in kept.items():
            shutil.copyfile(self.dir / name, backup)
        self.ev("progress", f"Fixing {len(issues)} problems seen in the frames")
        problem = "A reviewer looked at the frame at the end of each beat and found:\n" + "\n".join(
            f"- {i.beat_id}: {i.problem} Suggested fix: {i.fix}" for i in issues
        )
        try:
            code = await self._repair((self.dir / "scene.py").read_text(), problem, "qa_repair")
            await self._build(code, repairs_allowed=0)
        except Exception as e:
            reason = str(e) if isinstance(e, LessonError) else f"{type(e).__name__}: {e}"
            log.error("scene %s: the frame-QA repair failed (%s); keeping the render from before it", self.dir, reason)
            self.ev("progress", "The frame fix failed; keeping the earlier render")
            for name, backup in kept.items():
                os.replace(backup, self.dir / name)
            self._record("frame_qa_revert", None, reason)
        else:
            for backup in kept.values():
                backup.unlink()
        await self._frames()


async def _scenes_stage(lesson_dir: Path, lesson_id: str, plan: LessonPlan, timing: dict[str, dict],
                        ev: Callable) -> None:
    system = scene_system()
    builders = [_SceneBuilder(lesson_dir, lesson_id, plan, s, timing, system, ev) for s in plan.scenes]
    todo = [b for b in builders if not b.done()]
    if not todo:
        return
    ev("scenes", "start", f"Building {len(todo)} of {len(builders)} scenes")
    results = await asyncio.gather(*(b.run() for b in todo), return_exceptions=True)
    errors = [r for r in results if isinstance(r, BaseException)]
    for e in errors:
        if not isinstance(e, Exception):
            raise e
    if errors:
        raise LessonError("; ".join(str(e) if isinstance(e, LessonError) else f"{type(e).__name__}: {e}"
                                    for e in errors)) from errors[0]
    ev("scenes", "done", f"{len(builders)} scenes rendered")


def option_order(lesson_id: str, checkpoint_id: str, n: int) -> list[int]:
    """Deterministic shuffle: position i of the shown options holds plan option order[i]."""
    seed = int.from_bytes(hashlib.sha256(f"{lesson_id}/{checkpoint_id}".encode()).digest()[:8], "big")
    order = list(range(n))
    random.Random(seed).shuffle(order)
    return order


async def _assemble(lesson_dir: Path, lesson_id: str, plan: LessonPlan, context: dict, ev: Callable) -> None:
    manifest_path = lesson_dir / "manifest.json"
    if manifest_path.exists():
        return
    ev("assemble", "start", "Joining the scenes and writing captions")
    segments, scenes, cues, beat_end, offset = [], [], [], {}, 0.0
    for scene in plan.scenes:
        sdir = lesson_dir / "scenes" / scene.id
        padded = sdir / "padded.mp4"
        await asyncio.to_thread(media.pad_audio_to_video, sdir / "render.mp4", padded)
        length = await asyncio.to_thread(media.duration, padded)
        timings = {b["id"]: b for b in _read_json(sdir / "timings.json")["beats"]}
        spoken = {b["id"]: b["sentences"] for b in _read_json(sdir / "beats.json")["beats"]}
        for beat in scene.beats:
            start, end = offset + timings[beat.id]["start"], offset + timings[beat.id]["end"]
            cues += media.sentence_cues(start, end, spoken[beat.id], beat.sentences,
                                        lesson_dir / "audio" / f"{beat.id}.wav")
            beat_end[beat.id] = end
        scenes.append({"id": scene.id, "title": scene.title, "start": round(offset, 3), "end": round(offset + length, 3)})
        segments.append(padded)
        offset += length
    video = lesson_dir / "lesson.mp4"
    await asyncio.to_thread(media.concat, segments, video)
    await asyncio.to_thread(media.write_vtt, cues, lesson_dir / "captions.vtt")
    duration = await asyncio.to_thread(media.duration, video)

    answer_key, checkpoints = {}, []
    for cp in plan.checkpoints:
        order = option_order(lesson_id, cp.id, len(cp.options))
        answer_key[cp.id] = AnswerKeyEntry(
            kind=cp.kind,
            correct_choice=next(pos for pos, i in enumerate(order) if cp.options[i].correct),
            feedback=[cp.options[i].feedback for i in order],
        ).model_dump()
        checkpoints.append({
            "id": cp.id, "kind": cp.kind, "time": round(beat_end[cp.after_beat], 3), "question": cp.question,
            "options": [cp.options[i].text for i in order], "rewatch_scene": cp.rewatch_scene,
        })
    _write_json(lesson_dir / "answer_key.json", answer_key)
    media_url = f"/media/lessons/{lesson_id}"
    _write_json(manifest_path, {
        "lesson_id": lesson_id,
        "node_id": context["node"]["id"],
        "title": plan.title,
        "hook": plan.hook,
        "learning_goals": plan.learning_goals,
        "video": f"{media_url}/lesson.mp4",
        "captions": f"{media_url}/captions.vtt",
        "duration": round(duration, 3),
        "scenes": scenes,
        "checkpoints": sorted(checkpoints, key=lambda c: c["time"]),
        "final_question": {"question": plan.final_question.question},
    })
    ev("assemble", "done", f"Lesson ready: {duration / 60:.1f} min")


async def _assignment_stage(lesson_dir: Path, lesson_id: str, plan: LessonPlan, context: dict,
                            emit: Callable[[dict], None]) -> None:
    """The concept lesson's Apply task: assignment.apply.json (edu.assignments.make_spec), imported by the lesson job
    as the node's advanced set. A failure does not fail the lesson: ERROR log and an `assignment` error event; the
    node panel's practice request (POST /api/nodes/{id}/practice) writes the task again."""
    if (lesson_dir / "assignment.apply.json").exists():
        return

    def ev(status: str, message: str) -> None:
        emit({"type": "lesson", "lesson_id": lesson_id, "stage": "assignment", "status": status, "message": message})

    ev("start", "Writing the Apply task and checking its answer key")
    try:
        spec = await assignments.make_spec(context, plan.model_dump(), "apply", lesson_dir / "assignment.apply",
                                           lesson_id)
    except Exception as e:
        log.exception("lesson %s: writing the Apply task failed; the lesson goes on without it", lesson_id)
        ev("error", f"No Apply task: {type(e).__name__}: {e}. Ask for one from the topic's practice ladder.")
        return
    ev("done", f"Apply task written: {spec.title}")


async def generate_lesson(lesson_id: str, emit: Callable[[dict], None]) -> None:
    """Run every stage for data/lessons/<lesson_id>/ (context.json must exist); resumes from existing outputs."""
    lesson_dir = config.LESSONS_DIR / lesson_id
    context = _read_json(lesson_dir / "context.json")
    stage = "plan"

    def ev(stage_name: str, status: str, message: str, scene_id: str | None = None) -> None:
        nonlocal stage
        stage = stage_name
        event = {"type": "lesson", "lesson_id": lesson_id, "stage": stage_name, "status": status, "message": message}
        if scene_id:
            event["scene_id"] = scene_id
        emit(event)

    apply_task = None
    try:
        plan = await _plan_stage(lesson_dir, lesson_id, context, ev)
        if context["lesson_kind"] == "concept":
            apply_task = asyncio.create_task(_assignment_stage(lesson_dir, lesson_id, plan, context, emit))
        stage = "tts"
        timing = await _tts_stage(lesson_dir, plan, ev)
        stage = "scenes"
        await _scenes_stage(lesson_dir, lesson_id, plan, timing, ev)
        stage = "assemble"
        await _assemble(lesson_dir, lesson_id, plan, context, ev)
        if apply_task is not None:
            await apply_task
    except Exception as e:
        ev(stage, "error", str(e))
        raise
    finally:
        if apply_task is not None:
            apply_task.cancel()  # the lesson failed or was cancelled; no-op once the task has finished
