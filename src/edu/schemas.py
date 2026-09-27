"""Pydantic models shared by every module; the LLM-facing ones double as the JSON Schemas sent to claude -p.

IDs: scenes s1, s2, ...; beats s1b1, s1b2, ... (unique across the lesson); checkpoints c1, ...; criteria k1, ...
"""

import math
import re
import statistics
from typing import Literal

from pydantic import BaseModel

MAX_OPTION_LENGTH_RATIO = 2.0


Diagram = Literal[
    "flow", "cycle", "cause_effect", "timeline", "money_flow", "stack", "waterfall", "chart", "table",
    "schematic", "scale", "map", "math",
]
# A sanity ceiling for one TTS take, not a style limit: the voice guide's long sentences run to about 35 words, and
# captions split any sentence over two lines into cues (edu.render.media.caption_chunks).
MAX_SENTENCE_WORDS = 40
# A beat is one visual step: below 8 words it flashes past; 60 words hold one picture for about 24 s at 150 wpm.
MIN_BEAT_WORDS, MAX_BEAT_WORDS = 8, 60
# Sentence-length variety over a lesson. Measured (docs/v2/teachers/REPORT.md): 3Blue1Brown and Feynman run an SD of
# 13-18 words and a p90 of 42-50, and every 50-sentence window of their transcripts has SD >= 10 and p90 >= 32; the
# example passages written to the voice guide have SD 7.4 and p90 24 together; the staccato plans it replaces have SD
# 2.3-3.3 and p90 13-14. Checked only from VARIETY_MIN_SENTENCES on, since a short overview has too few to judge.
MIN_SENTENCE_SD, MIN_SENTENCE_P90, VARIETY_MIN_SENTENCES = 6.0, 20, 25
# A sentence end followed by another sentence. A period after a single letter (U.S., e.g.) or a title (Dr. Lee,
# St. Louis) ends an abbreviation, not a sentence.
_TITLES = ("Mr", "Mrs", "Ms", "Dr", "Prof", "St", "Mt", "Jr", "Sr", "vs")
_SENTENCE_BREAK = re.compile(
    r"(?<!\b[A-Za-z])" + "".join(rf"(?<!\b{t})" for t in _TITLES) + r"[.!?][\"\u201d']?\s+[A-Z0-9$]"
)


class Beat(BaseModel):
    id: str
    sentences: list[str]
    diagram: Diagram
    visual: str

    @property
    def narration(self) -> str:
        """The beat's sentences as one string (what the critique, frame QA and grading read)."""
        return " ".join(s.strip() for s in self.sentences)


class ScenePlan(BaseModel):
    id: str
    title: str
    goal: str
    beats: list[Beat]


class ColorRole(BaseModel):
    symbol: str
    color: str
    meaning: str


class Option(BaseModel):
    text: str
    correct: bool
    feedback: str


class Checkpoint(BaseModel):
    id: str
    kind: Literal["prediction", "check"]
    after_beat: str
    question: str
    options: list[Option]
    rewatch_scene: str


class Criterion(BaseModel):
    id: str
    kind: Literal["required", "misconception"]
    description: str
    weight: float
    critical: bool


class FinalQuestion(BaseModel):
    question: str
    reference_answer: str
    criteria: list[Criterion]


class LessonPlan(BaseModel):
    title: str
    hook: str
    learning_goals: list[str]
    misconceptions: list[str]
    color_roles: list[ColorRole]
    shared_setup: str
    scenes: list[ScenePlan]
    checkpoints: list[Checkpoint]
    final_question: FinalQuestion
    sources: list[str]


class PlanIssue(BaseModel):
    severity: Literal["must_fix", "nice_to_have"]
    where: str
    problem: str
    fix: str


class PlanCritique(BaseModel):
    issues: list[PlanIssue]


class SceneCode(BaseModel):
    code: str
    notes: str


class FrameIssue(BaseModel):
    beat_id: str
    severity: Literal["must_fix", "nice_to_have"]
    problem: str
    fix: str


class FrameReview(BaseModel):
    issues: list[FrameIssue]


class CriterionVerdict(BaseModel):
    id: str
    verdict: Literal["met", "not_met", "unclear"]
    evidence_quote: str
    rationale: str


class GradeOutput(BaseModel):
    verdicts: list[CriterionVerdict]
    feedback: str


class GradedCriterion(BaseModel):
    """One criterion after code checks; counted is False when the verdict was discarded (e.g. a non-verbatim quote)."""

    id: str
    kind: Literal["required", "misconception"]
    description: str
    verdict: Literal["met", "not_met", "unclear"]
    evidence_quote: str
    rationale: str
    counted: bool


class GradeResult(BaseModel):
    """What edu.grading.grade returns: score over required weights, passed = the grading half of the lesson gate."""

    score: float
    passed: bool
    verdicts: list[GradedCriterion]
    feedback: str


class AnswerKeyEntry(BaseModel):
    """One value of answer_key.json ({"<checkpoint_id>": entry}); choice indices and feedback are in shown order."""

    kind: Literal["prediction", "check"]
    correct_choice: int
    feedback: list[str]


def sentence_length_stats(sentences: list[str]) -> tuple[float, int]:
    """(population SD, nearest-rank p90) of the sentences' word counts."""
    lengths = sorted(len(s.split()) for s in sentences)
    return statistics.pstdev(lengths), lengths[math.ceil(0.9 * len(lengths)) - 1]


def sentence_variety_problems(sentences: list[str]) -> list[str]:
    """A lesson whose sentences are all about the same length reads as a metronome; one per failed measure."""
    if len(sentences) < VARIETY_MIN_SENTENCES:
        return []
    sd, p90 = sentence_length_stats(sentences)
    problems = []
    if sd < MIN_SENTENCE_SD:
        problems.append(
            f"sentence lengths barely vary (SD {sd:.1f} words, min {MIN_SENTENCE_SD:g}), so the narration sounds "
            "staccato; join related short sentences with the word that states their relation (because, which "
            "means, so, but), and keep a short sentence only where it lands a result"
        )
    if p90 < MIN_SENTENCE_P90:
        problems.append(
            f"almost no sentence is long (p90 {p90} words, min {MIN_SENTENCE_P90}); let about one sentence in five "
            "carry a whole thought of 20 to 35 words, its clauses joined by because, which, so or but"
        )
    return problems


def validate_plan(plan: LessonPlan) -> list[str]:
    """Structural and narration-shape problems in a plan, phrased so they can be sent back to the planner for a
    fix-up."""
    problems: list[str] = []
    beat_ids = [b.id for s in plan.scenes for b in s.beats]
    scene_ids = [s.id for s in plan.scenes]
    for label, ids in (
        ("scene", scene_ids),
        ("beat", beat_ids),
        ("checkpoint", [c.id for c in plan.checkpoints]),
        ("criterion", [k.id for k in plan.final_question.criteria]),
    ):
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            problems.append(f"duplicate {label} ids: {', '.join(duplicates)}")
    for s in plan.scenes:
        for b in s.beats:
            beat_words = sum(len(x.split()) for x in b.sentences)
            if not MIN_BEAT_WORDS <= beat_words <= MAX_BEAT_WORDS:
                problems.append(
                    f"beat {b.id} has {beat_words} words; use {MIN_BEAT_WORDS} to {MAX_BEAT_WORDS} (split a long beat "
                    "into two visual steps, or merge a short one into its neighbour)"
                )
            for k, sentence in enumerate(b.sentences, 1):
                words = len(sentence.split())
                if _SENTENCE_BREAK.search(sentence):
                    problems.append(
                        f"beat {b.id} sentence {k} holds more than one sentence; give each sentence its own entry: "
                        f"{sentence!r}"
                    )
                if words == 0:
                    problems.append(f"beat {b.id} sentence {k} is empty")
                elif words > MAX_SENTENCE_WORDS:
                    problems.append(
                        f"beat {b.id} sentence {k} has {words} words (max {MAX_SENTENCE_WORDS} for one TTS take); "
                        f"end it at a clause boundary and start a new sentence: {sentence!r}"
                    )
    problems += sentence_variety_problems([x for s in plan.scenes for b in s.beats for x in b.sentences])
    if len(plan.scenes) < 2:
        problems.append(f"the plan has {len(plan.scenes)} scene(s); at least 2 are required")
    for c in plan.checkpoints:
        if c.after_beat not in beat_ids:
            problems.append(f"checkpoint {c.id}: after_beat {c.after_beat!r} is not a beat id")
        if c.rewatch_scene not in scene_ids:
            problems.append(f"checkpoint {c.id}: rewatch_scene {c.rewatch_scene!r} is not a scene id")
        if len(c.options) != 3:
            problems.append(f"checkpoint {c.id}: has {len(c.options)} options; exactly 3 are required")
        n_correct = sum(o.correct for o in c.options)
        if n_correct != 1:
            problems.append(f"checkpoint {c.id}: has {n_correct} correct options; exactly 1 is required")
        lengths = [len(o.text.strip()) for o in c.options]
        if lengths and min(lengths) == 0:
            problems.append(f"checkpoint {c.id}: an option is empty")
        elif lengths and max(lengths) / min(lengths) > MAX_OPTION_LENGTH_RATIO:
            problems.append(
                f"checkpoint {c.id}: longest option is {max(lengths) / min(lengths):.1f}x the shortest "
                f"(max {MAX_OPTION_LENGTH_RATIO}); make the options similar in length"
            )
    return problems
