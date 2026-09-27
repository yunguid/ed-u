"""The voice tutor: answers a question the learner asks while a lesson is paused, from that lesson.

One `claude -p` call per question (edu.llm.stream_text, effort low, interactive), content in this order:
- a static block, identical for the whole lesson and so cached: title, hook, what the learner already studied,
  goals, misconceptions, colour roles, shared setup, the full narration as `[m:ss beat_id] text`, every
  checkpoint question and the final question;
- two frames, at t - 6 s and t (what confused the learner has often animated away by the time they ask);
- a dynamic block: where playback is paused, the current beat's planned visual, checkpoint states, this lesson's
  earlier questions and answers, and the question.

The answer is plain text ending with `[[see:<beat id>]]` or `[[see:none]]`; `Reply` strips that marker from the
streamed text and resolves it to a beat.
"""

import asyncio
import json
import logging
import re
import subprocess
import tempfile
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path

from edu import llm

log = logging.getLogger(__name__)

SYSTEM = (Path(__file__).parent / "prompts" / "tutor.md").read_text()
FRAME_LOOKBACK_S = 6.0
FRAME_WIDTH = 1280
LEARNED = {"learned", "practiced", "mastered"}
_MARKER = "[[see:"
_FINAL_MARKER = re.compile(r"\[\[see:([^\]]*)\]\]\s*$")


@dataclass(frozen=True)
class Beat:
    id: str
    start: float
    end: float
    narration: str
    visual: str


@dataclass(frozen=True)
class Lesson:
    id: str
    dir: Path
    plan: dict
    manifest: dict
    context: dict
    beats: list[Beat]

    @classmethod
    def load(cls, lesson_dir: Path) -> "Lesson":
        """Read a ready lesson's plan, manifest, context and per-scene beat timings."""
        plan = json.loads((lesson_dir / "plan.json").read_text())
        manifest = json.loads((lesson_dir / "manifest.json").read_text())
        context = json.loads((lesson_dir / "context.json").read_text())
        scene_start = {s["id"]: s["start"] for s in manifest["scenes"]}
        beats = []
        for scene in plan["scenes"]:
            timings = json.loads((lesson_dir / "scenes" / scene["id"] / "timings.json").read_text())
            at = {b["id"]: b for b in timings["beats"]}
            offset = scene_start[scene["id"]]
            for b in scene["beats"]:
                # v2 plans hold sentences; lessons planned before v2 (the delaunay1 fixture) hold narration
                narration = " ".join(b["sentences"]) if "sentences" in b else b["narration"]
                beats.append(Beat(b["id"], offset + at[b["id"]]["start"], offset + at[b["id"]]["end"], narration,
                                  b["visual"]))
        return cls(lesson_dir.name, lesson_dir, plan, manifest, context, beats)

    def beat_at(self, t: float) -> Beat:
        return next((b for b in reversed(self.beats) if b.start <= t + 1e-3), self.beats[0])

    def beat(self, beat_id: str | None) -> Beat | None:
        return next((b for b in self.beats if b.id == beat_id), None)


def clock(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def static_block(lesson: Lesson) -> str:
    """Everything that stays the same for the whole lesson: the cached prefix of every question."""
    plan, manifest = lesson.plan, lesson.manifest
    lines = [f"# Lesson: {plan['title']}", plan.get("hook", ""), ""]
    studied = [b for b in lesson.context.get("builds_on", []) if b["stage"] in LEARNED]
    if studied:
        lines.append("The learner already studied: " + "; ".join(f"{b['title']} ({b['summary']})" for b in studied))
    lines.append("Learning goals: " + " | ".join(plan["learning_goals"]))
    lines.append("Misconceptions this lesson targets: " + " | ".join(plan["misconceptions"]))
    # the plan's colours are manim constants (RED, GREY_B); an answer copied them in capitals ("the RED shrink pull")
    colors = "; ".join(f"{c['color'].split('_')[0].lower()} = {c['symbol']}" for c in plan["color_roles"])
    lines.append("Colors on screen: " + colors)
    if plan.get("shared_setup"):
        lines.append("Shared setup: " + plan["shared_setup"])
    lines += ["", "# Narration (start time, beat id)"]
    lines += [f"[{clock(b.start)} {b.id}] {b.narration}" for b in lesson.beats]
    lines += ["", "# Checkpoints (multiple choice, shown at the given time)"]
    lines += [f"- {c['id']} at {clock(c['time'])}: {c['question']}" for c in manifest["checkpoints"]]
    lines.append(f"- final question, after the video: {manifest['final_question']['question']}")
    return "\n".join(lines)


def dynamic_block(lesson: Lesson, t: float, question: str, via: str, history: list[dict], answered: set[str],
                  frame_labels: list[str]) -> str:
    """Where playback is, what is on screen, checkpoint states, earlier Q&A (tutor_qa rows) and the question.
    `answered` holds the local ids (c1.., 'final') of items the learner has a graded answer for."""
    now = lesson.beat_at(t)
    i = lesson.beats.index(now)
    playback = f"Paused at {clock(t)}, {t - now.start:.0f} s into beat {now.id}."
    if i + 1 < len(lesson.beats):
        playback += f" Beats from {lesson.beats[i + 1].id} on have not played yet."
    lines = ["# Playback", playback, "", "# On screen", f"Plan for beat {now.id}: {now.visual}"]
    if i > 0 and t - now.start < FRAME_LOOKBACK_S:
        lines.append(f"Plan for the beat before, {lesson.beats[i - 1].id}: {lesson.beats[i - 1].visual}")
    if frame_labels:
        lines.append("Attached frames, in order: " + ", ".join(frame_labels) + ".")
    lines += ["", "# Checkpoint states"]
    for c in lesson.manifest["checkpoints"]:
        # An unanswered check is never done with, wherever playback is: the Theater stops on one the learner seeked
        # past (its card may be open beside the typed box), and the gate counts first answers. A prediction is not
        # scored, and once the video played past it the narration has given its answer.
        state = ("answered" if c["id"] in answered
                 else "not answered yet: do not reveal its answer" if c["kind"] == "check" or c["time"] >= t
                 else "skipped")
        lines.append(f"- {c['id']}: {state}")
    lines.append("- final question: " + ("answered" if "final" in answered else "upcoming: do not answer it for them"))
    if history:
        lines += ["", "# Earlier questions in this lesson"]
        lines += [f"At {clock(qa['t'])} they asked: {qa['question']}\nYou answered: {qa['answer']}" for qa in history]
    label = "speech-to-text" if via == "voice" else "typed"
    lines += ["", f"# The learner's question ({label})", question]
    return "\n".join(lines)


def extract_frames(lesson: Lesson, t: float, out_dir: Path) -> list[tuple[str, Path]]:
    """JPEG frames of lesson.mp4 at t - FRAME_LOOKBACK_S (when t allows) and at t, as (label, path)."""
    t = min(t, lesson.manifest["duration"] - 0.05)
    times = ([("6 s before the pause", t - FRAME_LOOKBACK_S)] if t >= FRAME_LOOKBACK_S else []) + [("at the pause", t)]
    frames = []
    for label, ts in times:
        path = out_dir / f"frame_{ts:.2f}.jpg"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{ts:.3f}", "-i", str(lesson.dir / "lesson.mp4"),
             "-frames:v", "1", "-vf", f"scale={FRAME_WIDTH}:-2", "-q:v", "3", str(path)],
            check=True, capture_output=True,
        )
        frames.append((label, path))
    return frames


class Reply:
    """Collects a streamed answer. feed() returns the text that is safe to show now, holding back anything that
    may be the start of the final [[see:...]] marker (and trailing whitespace); finish() returns the rest of the
    answer and sets `text` (the whole answer without the marker) and `see_beat` (a beat of the lesson, or None)."""

    def __init__(self, lesson: Lesson) -> None:
        self.lesson = lesson
        self.raw = ""
        self.shown = 0
        self.text = ""
        self.see_beat: str | None = None

    def feed(self, chunk: str) -> str:
        self.raw += chunk
        hold = self.raw.find(_MARKER)
        if hold < 0:
            hold = next((len(self.raw) - k for k in range(len(_MARKER) - 1, 0, -1)
                         if self.raw.endswith(_MARKER[:k])), len(self.raw))
        end = len(self.raw[:hold].rstrip())
        if end <= self.shown:
            return ""
        out, self.shown = self.raw[self.shown:end], end
        return out

    def finish(self) -> str:
        match = _FINAL_MARKER.search(self.raw)
        if match is None:
            log.error("tutor answer for lesson %s ends without a [[see:...]] marker: %r", self.lesson.id,
                      self.raw[-200:])
            self.text = self.raw.rstrip()
        else:
            self.text = self.raw[: match.start()].rstrip()
            see = match.group(1).strip()
            if see != "none" and self.lesson.beat(see) is None:
                log.error("tutor answer for lesson %s names beat %r, which the lesson does not have; no replay link",
                          self.lesson.id, see)
            elif see != "none":
                self.see_beat = see
        out = self.text[self.shown:]
        self.shown = len(self.text)
        return out


async def stream_answer(lesson: Lesson, t: float, question: str, via: str, history: list[dict],
                        answered: set[str], reply: Reply) -> AsyncIterator[str]:
    """Yield the answer's visible text as it streams; `reply` holds the full answer and its beat afterwards.
    The frames live in a temp dir that is deleted when the call ends."""
    with tempfile.TemporaryDirectory(prefix="edu-tutor-") as tmp:
        frames = await asyncio.to_thread(extract_frames, lesson, t, Path(tmp))
        chunks = llm.stream_text(
            label="tutor", system=SYSTEM, prefix=static_block(lesson),
            prompt=dynamic_block(lesson, t, question, via, history, answered, [label for label, _ in frames]),
            images=[path for _, path in frames], effort="low", interactive=True, timeout_s=120, lesson_id=lesson.id,
        )
        async with aclosing(chunks):
            async for chunk in chunks:
                if text := reply.feed(chunk):
                    yield text
    if text := reply.finish():
        yield text
