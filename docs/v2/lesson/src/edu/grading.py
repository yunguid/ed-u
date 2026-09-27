"""Grade a learner's open-ended answer against the lesson's binary rubric with one structured Claude call."""

import logging
import re
from pathlib import Path

from edu import llm
from edu.schemas import FinalQuestion, GradedCriterion, GradeOutput, GradeResult

log = logging.getLogger(__name__)

PASS_SCORE = 0.7
_SYSTEM = (Path(__file__).parent / "prompts" / "grade.md").read_text()
_ANSWER_TAG = re.compile(r"<\s*/?\s*learner_answer\s*>", re.IGNORECASE)
_NON_ANSWERS = {
    "", "idk", "i dont know", "i do not know", "dont know", "do not know", "no idea", "i have no idea",
    "not sure", "im not sure", "i am not sure", "no clue", "i have no clue", "pass", "dunno", "i dunno",
}


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def is_non_answer(answer: str) -> bool:
    """True for an empty answer or a bare "I don't know"."""
    words = re.sub(r"[^\w\s]", "", answer.casefold().replace("'", "").replace("’", ""))
    return " ".join(words.split()) in _NON_ANSWERS


def _without_answer_tags(answer: str) -> str:
    """Remove answer tags until none is left, so nested fragments cannot reassemble into a tag."""
    while True:
        stripped = _ANSWER_TAG.sub("", answer)
        if stripped == answer:
            return answer
        answer = stripped


def _prompt(fq: FinalQuestion, answer: str) -> str:
    criteria = "\n".join(
        f"- {c.id} ({c.kind}{', critical' if c.critical else ''}): {c.description}" for c in fq.criteria
    )
    safe_answer = _without_answer_tags(answer)
    return (
        f"Question:\n{fq.question}\n\nReference answer (one correct answer, not the only one):\n"
        f"{fq.reference_answer}\n\nCriteria:\n{criteria}\n\n"
        f"<learner_answer>\n{safe_answer}\n</learner_answer>\n\n"
        "Return one verdict per criterion id, in the order listed."
    )


def score(fq: FinalQuestion, answer: str, output: GradeOutput) -> GradeResult:
    """Apply the code-side checks to raw verdicts: a "met" whose quote is not in the answer is not counted."""
    returned = {v.id: v for v in output.verdicts}
    haystack = _normalize(answer)
    graded: list[GradedCriterion] = []
    for c in fq.criteria:
        v = returned.get(c.id)
        if v is None:
            log.error("grader returned no verdict for criterion %s; it counts as not met", c.id)
            graded.append(GradedCriterion(
                id=c.id, kind=c.kind, description=c.description, verdict="unclear", evidence_quote="",
                rationale="The grader returned no verdict for this criterion.", counted=False,
            ))
            continue
        quote = _normalize(v.evidence_quote)
        counted = v.verdict != "met" or (bool(quote) and quote in haystack)
        graded.append(GradedCriterion(
            id=c.id, kind=c.kind, description=c.description, verdict=v.verdict,
            evidence_quote=v.evidence_quote, rationale=v.rationale, counted=counted,
        ))
    met = {g.id for g in graded if g.verdict == "met" and g.counted}
    required = [c for c in fq.criteria if c.kind == "required"]
    total = sum(c.weight for c in required)
    value = sum(c.weight for c in required if c.id in met) / total if total > 0 else 0.0
    passed = (
        value >= PASS_SCORE
        and all(c.id in met for c in required if c.critical)
        and not any(c.id in met for c in fq.criteria if c.kind == "misconception")
    )
    return GradeResult(score=round(value, 4), passed=passed, verdicts=graded, feedback=output.feedback)


async def grade(final_question: FinalQuestion, answer: str, *, lesson_id: str | None = None) -> GradeResult:
    """Grade `answer`; empty and "I don't know" answers score 0 without calling Claude."""
    if is_non_answer(answer):
        return GradeResult(
            score=0.0,
            passed=False,
            verdicts=[
                GradedCriterion(
                    id=c.id, kind=c.kind, description=c.description, verdict="not_met", evidence_quote="",
                    rationale="No answer was given.", counted=True,
                )
                for c in final_question.criteria
            ],
            feedback="No answer yet. Rewatch the lesson, then try explaining it in your own words.",
        )
    output = await llm.structured(
        label="grade", system=_SYSTEM, prompt=_prompt(final_question, answer), schema=GradeOutput,
        effort="medium", timeout_s=300, lesson_id=lesson_id, interactive=True,
    )
    return score(final_question, answer, output)
