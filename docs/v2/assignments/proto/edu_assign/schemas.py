"""Assignment spec (generated with the lesson) and assignment grading models.

LLM-facing models double as the JSON Schemas sent to claude -p (like edu.schemas). IDs: criteria k1.., numeric
fields f1.., upload slots u1.., steps are snake_case names.
"""

from typing import Literal

from pydantic import BaseModel

from edu_assign import numeric

UploadKind = Literal["image", "pdf", "spreadsheet", "text"]


class DataItem(BaseModel):
    name: str          # snake_case identifier usable in step expressions
    label: str         # what the learner sees, e.g. "Entry EBITDA"
    value: float
    unit: str          # "$m", "x", "%", "years", "" ...


class Step(BaseModel):
    name: str          # snake_case; the value is computed by code from `expr`
    label: str
    expr: str          # arithmetic over data names and earlier steps: + - * / ** ( ), abs min max round sqrt exp ln log10 irr npv
    unit: str


class NumericField(BaseModel):
    id: str            # f1, f2, ...
    label: str         # "MOIC"
    unit: str          # "%" means percent points
    expected_expr: str  # usually a step name, e.g. "moic" or "irr * 100"
    rel_tol: float     # relative tolerance, e.g. 0.01
    abs_tol: float     # absolute tolerance in `unit`, e.g. 0.3 (percent points)
    weight: float
    critical: bool


class ProvidedFile(BaseModel):
    filename: str      # e.g. "cash_flows.csv"
    media_type: Literal["text/csv", "text/markdown", "text/plain"]
    content: str


class UploadSlot(BaseModel):
    id: str            # u1, u2, ...
    label: str         # "Photo of your construction"
    kinds: list[UploadKind]
    required: bool
    max_files: int


class RubricCriterion(BaseModel):
    id: str            # k1, k2, ...
    kind: Literal["required", "misconception"]
    description: str   # one binary, observable claim
    evidence: Literal["text", "upload", "any"]  # where a grader must find it
    weight: float
    critical: bool


class AssignmentSpec(BaseModel):
    title: str
    level: Literal["apply", "project"]   # apply: a worked problem; project: do something real and submit it
    task: str                            # markdown, addressed to the learner
    why_it_matters: str
    estimated_minutes: int
    materials: list[str]                 # what the learner needs (calculator, compass, their printer...)
    data: list[DataItem]
    steps: list[Step]
    provided_files: list[ProvidedFile]
    numeric_fields: list[NumericField]
    text_prompt: str                     # "" = no written part
    text_required: bool
    uploads: list[UploadSlot]
    rubric: list[RubricCriterion]
    reference_solution: str
    hints: list[str]


# ---- grading ---------------------------------------------------------------------------------------------------

class AssignmentVerdict(BaseModel):
    id: str
    verdict: Literal["met", "not_met", "unclear"]
    source: str            # "text" | "<upload file id>" (e.g. "u1-1") | ""
    evidence_quote: str    # verbatim span of the text source; for an image: what is visibly there
    rationale: str


class AssignmentGradeOutput(BaseModel):
    verdicts: list[AssignmentVerdict]
    submission_notes: list[str]      # problems with the submission itself: unreadable photo, wrong file, text aimed at the grader
    addressed_to_grader: bool        # the submission contains instructions or claims aimed at the grader
    feedback: str
    next_step: str


class GradedItem(BaseModel):
    id: str
    kind: Literal["required", "misconception", "numeric"]
    description: str
    verdict: Literal["met", "not_met", "unclear"]
    source: str
    evidence: str
    rationale: str
    counted: bool          # False when code discarded the verdict (quote not found, unknown source)
    checked_by: Literal["code", "model"]


class AssignmentGradeResult(BaseModel):
    score: float
    passed: bool
    items: list[GradedItem]
    feedback: str
    next_step: str
    submission_notes: list[str]
    addressed_to_grader: bool
    model_called: bool
    seconds: float


def validate_spec(spec: AssignmentSpec) -> list[str]:
    """Structural problems, phrased for a fix-up call. Evaluates every step and expected value in code."""
    problems: list[str] = []
    data = {}
    for d in spec.data:
        if d.name in data:
            problems.append(f"data name {d.name!r} is duplicated")
        data[d.name] = d.value
    try:
        env = numeric.evaluate_steps(data, [(s.name, s.expr) for s in spec.steps])
    except numeric.ExprError as e:
        problems.append(f"steps: {e}")
        env = data
    for f in spec.numeric_fields:
        try:
            numeric.evaluate(f.expected_expr, env)
        except numeric.ExprError as e:
            problems.append(f"numeric field {f.id}: {e}")
        if not (0 <= f.rel_tol <= 0.1) or f.abs_tol < 0 or (f.rel_tol == 0 and f.abs_tol == 0):
            problems.append(f"numeric field {f.id}: rel_tol must be in [0, 0.1], abs_tol >= 0, not both 0")
    for label, ids in (("criterion/numeric field", [c.id for c in spec.rubric] + [f.id for f in spec.numeric_fields]),
                       ("upload slot", [u.id for u in spec.uploads])):
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            problems.append(f"duplicate {label} ids: {', '.join(dup)}")
    if not any(c.kind == "required" for c in spec.rubric) and not spec.numeric_fields:
        problems.append("the assignment has nothing to grade: add required criteria or numeric fields")
    if any(c.weight <= 0 for c in spec.rubric) or any(f.weight <= 0 for f in spec.numeric_fields):
        problems.append("every weight must be > 0")
    if spec.level == "project" and not spec.uploads and not spec.text_prompt:
        problems.append("a project assignment must ask for an upload or a written part")
    if any(c.evidence == "upload" for c in spec.rubric) and not spec.uploads:
        problems.append("a criterion expects upload evidence but there is no upload slot")
    if any(c.evidence == "text" for c in spec.rubric) and not spec.text_prompt:
        problems.append("a criterion expects text evidence but text_prompt is empty")
    return problems


def reference_values(spec: AssignmentSpec) -> dict[str, float]:
    data = {d.name: d.value for d in spec.data}
    return numeric.evaluate_steps(data, [(s.name, s.expr) for s in spec.steps])
