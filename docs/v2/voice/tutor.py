"""Voice tutor prototype: a spoken question during a lesson -> transcript -> lesson context -> answer.

Stages (each returns its own timing so the e2e script can report them):
  decode + speech gate  ffmpeg -> 16 kHz float32, energy gate (rejects presses with no speech)
  transcribe            mlx-whisper, model kept resident
  context               lesson plan + beat at time t + frames at t-6 s and t + checkpoints + prior Q&A
  answer                edu.llm.structured (claude -p) -> TutorAnswer
"""

import json
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / "snap"))  # read-only snapshot of ed-u's src/edu
from edu import llm  # noqa: E402

SR = 16000
STT_REPO = "mlx-community/whisper-small.en-mlx"  # results/stt_summary.json: best jargon recall, 0.18 s p50
FRAME_LOOKBACK_S = 6.0


# ---------- audio ----------

def decode(audio: Path) -> np.ndarray:
    """Any browser recording (webm/opus, mp4/aac, wav) -> mono 16 kHz float32."""
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(audio), "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


@dataclass
class Gate:
    speech: bool
    voiced_s: float
    seconds: float
    threshold_db: float
    spread_db: float


def speech_gate(x: np.ndarray, min_voiced_s: float = 0.4, min_spread_db: float = 6.0) -> Gate:
    """Energy gate. Whisper with a vocabulary prompt turns a press with no speech into the prompt text
    repeated (measured: results/stt_*.json "edge"), so nothing without speech may reach it.

    Speech = enough 20 ms frames above -45 dBFS and 6 dB over the quiet floor, AND a frame-energy spread
    (p90 - p10) of at least 6 dB: syllables modulate energy, a fan or hum does not."""
    hop = SR // 50
    n = len(x) // hop
    if n == 0:
        return Gate(False, 0.0, round(len(x) / SR, 2), 0.0, 0.0)
    frames = x[: n * hop].reshape(n, hop)
    db = 20 * np.log10(np.sqrt(np.mean(frames**2, axis=1)) + 1e-9)
    p10, p90 = (float(v) for v in np.percentile(db, [10, 90]))
    threshold = max(-45.0, p10 + 6.0)
    voiced = float(np.sum(db > threshold)) * hop / SR
    spread = p90 - p10
    return Gate(voiced >= min_voiced_s and spread >= min_spread_db, round(voiced, 2), round(len(x) / SR, 2),
                round(threshold, 1), round(spread, 1))


def stt_prompt(plan: dict) -> str:
    """Vocabulary hint for Whisper: the title and the color-role names, whole phrases ending in a full stop.
    A prompt cut mid-word made small.en drop the question's first words ("Wait, why is"); this one measured
    WER 0.2%, jargon 60/60 on the noisy Delaunay questions."""
    return plan["title"] + ". " + ", ".join(c["symbol"] for c in plan["color_roles"]) + "."


def transcribe(x: np.ndarray, prompt: str | None) -> str:
    import mlx_whisper

    r = mlx_whisper.transcribe(
        x, path_or_hf_repo=STT_REPO, language="en", initial_prompt=prompt,
        condition_on_previous_text=False, verbose=None,
    )
    return r["text"].strip()


# ---------- lesson context ----------

@dataclass
class BeatAt:
    id: str
    scene_id: str
    start: float
    end: float
    narration: str
    visual: str


@dataclass
class Lesson:
    dir: Path
    plan: dict
    manifest: dict
    context: dict
    beats: list[BeatAt] = field(default_factory=list)

    @classmethod
    def load(cls, lesson_dir: Path) -> "Lesson":
        plan = json.loads((lesson_dir / "plan.json").read_text())
        manifest = json.loads((lesson_dir / "manifest.json").read_text())
        ctx_path = lesson_dir / "context.json"
        context = json.loads(ctx_path.read_text()) if ctx_path.exists() else {}
        scene_start = {s["id"]: s["start"] for s in manifest["scenes"]}
        beats = []
        for scene in plan["scenes"]:
            timings = json.loads((lesson_dir / "scenes" / scene["id"] / "timings.json").read_text())
            at = {b["id"]: b for b in timings["beats"]}
            for b in scene["beats"]:
                t = at[b["id"]]
                off = scene_start[scene["id"]]
                beats.append(BeatAt(b["id"], scene["id"], off + t["start"], off + t["end"], b["narration"], b["visual"]))
        return cls(lesson_dir, plan, manifest, context, beats)

    def beat_at(self, t: float) -> BeatAt:
        return next((b for b in reversed(self.beats) if b.start <= t + 1e-3), self.beats[0])


def clock(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def extract_frames(lesson: Lesson, t: float, out_dir: Path) -> list[tuple[str, Path]]:
    """The paused frame, plus the frame FRAME_LOOKBACK_S earlier: what confused the learner has often
    already animated away by the time they press the button (measured on delaunay1 at 4:22)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = []
    times = ([("6 s before the pause", t - FRAME_LOOKBACK_S)] if t >= FRAME_LOOKBACK_S else []) + [("at the pause", t)]
    for label, ts in times:
        path = out_dir / f"frame_{ts:.2f}.jpg"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{ts:.3f}", "-i", str(lesson.dir / "lesson.mp4"),
             "-frames:v", "1", "-vf", "scale=1280:-2", "-q:v", "3", str(path)],
            check=True, capture_output=True,
        )
        shots.append((label, path))
    return shots


@dataclass
class QA:
    t: float
    question: str
    answer: str


class TutorAnswer(BaseModel):
    answer: str = Field(
        description="What the learner reads: 2-5 short sentences, at most about 90 words. Inline math as $...$ (KaTeX). "
        "No headings, no bullet lists, no display math."
    )
    spoken: str = Field(
        description="The same answer to be read aloud: plain words only, no symbols, no LaTeX, at most about 60 words."
    )
    see_beat: str | None = Field(
        description="Id of one beat from the transcript whose moment shows this best (earlier to rewatch, or later "
        "if the lesson answers it soon), or null."
    )


SYSTEM = """You are the tutor sitting beside a learner who is watching an animated lesson in the style of 3Blue1Brown. \
The learner paused the video and asked a question out loud. You get the lesson plan, the narration so far, where \
playback is paused, the frames on screen, and earlier questions from this lesson.

How to answer:
- Answer the question they asked, about what is on screen and what was just said. Start with the answer itself, \
never with praise or a restatement of the question.
- Use the lesson's own names, labels and colors (for example "the blue edge", "seed D") so the learner can find \
things on screen.
- Keep it short: one idea, 2-5 sentences. If the question rests on one of the listed misconceptions, name the \
wrong idea and correct it directly.
- Do not give away the answers to upcoming checkpoints or the final question. If the question is about one of \
them, explain the idea without solving that exact item.
- If the lesson covers this in a later beat, give a short answer and point to that beat with see_beat.
- The question comes from speech recognition and may have misheard words. Read it charitably in the context of \
the lesson. If it is still unclear, ask one short clarifying question as your answer.
- If the question is outside this lesson, answer briefly anyway."""


def build_static(lesson: Lesson) -> str:
    """Everything that stays the same for the whole lesson, so it can be a cached prefix."""
    plan, manifest = lesson.plan, lesson.manifest
    lines = [f"# Lesson: {plan['title']}", plan.get("hook", ""), ""]
    learned = [a for a in lesson.context.get("ancestors", []) if a.get("state") == "learned"]
    if learned:
        lines.append("The learner already studied: " + "; ".join(f"{a['title']} ({a['summary']})" for a in learned))
    lines.append("Learning goals: " + " | ".join(plan["learning_goals"]))
    lines.append("Misconceptions this lesson targets: " + " | ".join(plan["misconceptions"]))
    lines.append("Colors on screen: " + "; ".join(f"{c['color']} = {c['symbol']}" for c in plan["color_roles"]))
    lines += ["", "# Narration (start time, beat id)"]
    lines += [f"[{clock(b.start)} {b.id}] {b.narration}" for b in lesson.beats]
    lines += ["", "# Checkpoints (multiple choice, shown at the given time)"]
    lines += [f"- {c['id']} at {clock(c['time'])}: {c['question']}" for c in manifest["checkpoints"]]
    lines.append(f"- final question, after the video: {manifest['final_question']['question']}")
    return "\n".join(lines)


def build_dynamic(lesson: Lesson, t: float, question: str, history: list[QA], frames: list[tuple[str, Path]],
                  answered: set[str]) -> str:
    """Where playback is, what is on screen, checkpoint states, earlier Q&A, and the question."""
    now = lesson.beat_at(t)
    i = lesson.beats.index(now)
    lines = ["# Playback", f"Paused at {clock(t)}, {t - now.start:.0f} s into beat {now.id}. "
             + (f"Beats from {lesson.beats[i + 1].id} on have not played yet." if i + 1 < len(lesson.beats) else ""),
             "", "# On screen", f"Plan for beat {now.id}: {now.visual}"]
    if i > 0 and t - now.start < FRAME_LOOKBACK_S:
        lines.append(f"Plan for the beat before, {lesson.beats[i - 1].id}: {lesson.beats[i - 1].visual}")
    if frames:
        lines.append("Attached frames, in order: " + ", ".join(label for label, _ in frames) + ".")
    lines += ["", "# Checkpoint states"]
    for c in lesson.manifest["checkpoints"]:
        state = "answered" if c["id"] in answered else ("upcoming: do not reveal its answer" if c["time"] > t else "skipped")
        lines.append(f"- {c['id']}: {state}")
    lines.append("- final question: upcoming: do not answer it for them")
    if history:
        lines += ["", "# Earlier questions in this lesson"]
        for qa in history:
            lines.append(f"At {clock(qa.t)} they asked: {qa.question}\nYou answered: {qa.answer}")
    lines += ["", "# The learner's question (speech-to-text)", question]
    return "\n".join(lines)


def build_prompt(lesson: Lesson, t: float, question: str, history: list[QA], frames: list[tuple[str, Path]],
                 answered: set[str]) -> str:
    return build_static(lesson) + "\n\n" + build_dynamic(lesson, t, question, history, frames, answered)


async def answer(lesson: Lesson, t: float, question: str, history: list[QA], *, effort: str,
                 frames: list[tuple[str, Path]], answered: set[str]) -> TutorAnswer:
    prompt = build_prompt(lesson, t, question, history, frames, answered)
    return await llm.structured(
        label="tutor", system=SYSTEM, prompt=prompt, schema=TutorAnswer, effort=effort,
        images=[p for _, p in frames], timeout_s=120, lesson_id=lesson.dir.name, interactive=True,
    )


def timed(fn, *args, **kwargs):
    t = time.monotonic()
    out = fn(*args, **kwargs)
    return out, round(time.monotonic() - t, 3)


def tmpdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="tutor-", dir=HERE / "results"))
