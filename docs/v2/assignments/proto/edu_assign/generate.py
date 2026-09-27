"""Generate an AssignmentSpec for a node (a pipeline stage that runs beside tts/scenes), then check it in code and
with a blind solve: a second call sees only what the learner sees and must reach the code-computed numbers."""

import json
import math
from pathlib import Path

from pydantic import BaseModel

from edu_assign import llm2, numeric
from edu_assign.schemas import AssignmentSpec, reference_values, validate_spec

SYSTEM = (Path(__file__).parent / "prompts" / "assignment.md").read_text()
BLIND_SYSTEM = (
    "You are checking a practice assignment before a learner sees it. Answer each numeric field from the task and "
    "data given, in the unit the field asks for. Return only the numbers."
)


class BlindAnswer(BaseModel):
    id: str
    value: float


class BlindSolution(BaseModel):
    answers: list[BlindAnswer]


def learner_view(spec: AssignmentSpec) -> dict:
    """What the UI shows before grading: no steps, expected values, tolerances, misconceptions or reference."""
    return {
        "title": spec.title, "level": spec.level, "task": spec.task, "why_it_matters": spec.why_it_matters,
        "estimated_minutes": spec.estimated_minutes, "materials": spec.materials,
        "data": [d.model_dump() for d in spec.data], "provided_files": [f.model_dump() for f in spec.provided_files],
        "numeric_fields": [{"id": f.id, "label": f.label, "unit": f.unit} for f in spec.numeric_fields],
        "text_prompt": spec.text_prompt, "text_required": spec.text_required,
        "uploads": [u.model_dump() for u in spec.uploads],
    }  # no rubric: generated criteria descriptions state the answer (e.g. the photo spec's detour_argument)


def _prompt(node: dict, lesson: dict, level: str, learner_context: str) -> str:
    return (
        f"# Node\n{json.dumps(node, indent=1)}\n\n# Lesson\n{json.dumps(lesson, indent=1)}\n\n"
        f"# Level to write\n{level}\n\n# Learner context\n{learner_context or '(none given)'}\n"
    )


async def generate(node: dict, lesson: dict, level: str, learner_context: str) -> tuple[AssignmentSpec, list[dict]]:
    records = []
    spec, rec = await llm2.structured(label="assignment", system=SYSTEM, prompt=_prompt(node, lesson, level, learner_context),
                                      schema=AssignmentSpec, effort="high")
    records.append(rec)
    problems = validate_spec(spec)
    if problems:
        spec, rec = await llm2.structured(
            label="assignment_fix", system=SYSTEM, schema=AssignmentSpec, effort="medium",
            prompt=_prompt(node, lesson, level, learner_context)
            + f"\n# Your previous spec\n{spec.model_dump_json(indent=1)}\n\n# Problems found by code\n"
            + "\n".join(f"- {p}" for p in problems) + "\n\nReturn the corrected spec.",
        )
        records.append(rec)
        problems = validate_spec(spec)
        if problems:
            raise ValueError(f"assignment spec still invalid: {problems}")
    return spec, records


async def blind_check(spec: AssignmentSpec) -> tuple[list[str], BlindSolution | None, dict | None]:
    """Mismatches between an independent solve of the learner-visible task and the code-computed answer key."""
    if not spec.numeric_fields:
        return [], None, None
    view = learner_view(spec)
    sol, rec = await llm2.structured(label="assignment_blind", system=BLIND_SYSTEM, schema=BlindSolution,
                                     effort="medium", prompt=json.dumps(view, indent=1))
    ref = reference_values(spec)
    got = {a.id: a.value for a in sol.answers}
    problems = []
    for f in spec.numeric_fields:
        expected = numeric.evaluate(f.expected_expr, ref)
        v = got.get(f.id)
        if v is None or not math.isclose(v, expected, rel_tol=f.rel_tol, abs_tol=f.abs_tol):
            problems.append(f"{f.id} ({f.label}): an independent solve of the task got {v}, the steps give {expected:.6g}")
    return problems, sol, rec
