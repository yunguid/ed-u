"""Pydantic models shared by every module; the LLM-facing ones double as the JSON Schemas sent to claude -p.

IDs: scenes s1, s2, ...; beats s1b1, s1b2, ... (unique across the lesson); checkpoints c1, ...; criteria k1, ...
"""

import re
from typing import Literal

from pydantic import BaseModel

MAX_OPTION_LENGTH_RATIO = 2.0


Diagram = Literal[
    "flow", "cycle", "cause_effect", "timeline", "money_flow", "stack", "waterfall", "chart", "table",
    "schematic", "scale", "map", "math",
]
MAX_SENTENCE_WORDS = 20
MAX_BEAT_SENTENCES = 3
_SENTENCE_BREAK = re.compile(r"[.!?][\"\u201d']?\s+[A-Z0-9$]")  # a sentence end followed by another sentence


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


class ProposedNode(BaseModel):
    key: str
    title: str
    summary: str
    learning_goals: list[str]
    prereq_keys: list[str]


class CurriculumProposal(BaseModel):
    nodes: list[ProposedNode]
    focus_key: str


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


def validate_plan(plan: LessonPlan) -> list[str]:
    """Structural problems in a plan, phrased so they can be sent back to the planner for a fix-up."""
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
            if not 1 <= len(b.sentences) <= MAX_BEAT_SENTENCES:
                problems.append(f"beat {b.id} has {len(b.sentences)} sentences; use 1 to {MAX_BEAT_SENTENCES}")
            for k, sentence in enumerate(b.sentences, 1):
                words = len(sentence.split())
                if _SENTENCE_BREAK.search(sentence):
                    problems.append(
                        f"beat {b.id} sentence {k} holds more than one sentence; give each sentence its own entry "
                        f"(split the beat if it then has more than {MAX_BEAT_SENTENCES}): {sentence!r}"
                    )
                if words == 0:
                    problems.append(f"beat {b.id} sentence {k} is empty")
                elif words > MAX_SENTENCE_WORDS:
                    problems.append(
                        f"beat {b.id} sentence {k} has {words} words (max {MAX_SENTENCE_WORDS}); split it into two "
                        f"sentences or cut words: {sentence!r}"
                    )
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
