"""Apply and Project tasks: the AssignmentSpec, its generation from a lesson plan (checked in code and by a blind
solve), what the learner sees, and grading (numbers by code, then one Claude call over the text and files).

Contracts other modules rely on:

- LLM-facing models double as the JSON Schemas sent to claude -p. IDs: criteria k1.., numeric fields f1.., upload
  slots u1.., steps are snake_case names. The model does no arithmetic in the answer key: `steps` are expressions
  evaluated by edu.numeric in order, and every expected value is code-computed (reference_values).
- make_spec(context, plan, level, stem) writes the task for a concept lesson: one generate call, validate_spec, one
  fix-up call if needed, then a blind check (a numbers-only call that sees only learner_view(spec) must land within
  every field's tolerance). It writes <stem>.draft.json (the first spec), <stem>.problems.json, <stem>.blind.json
  and, only when everything passed, <stem>.json; otherwise it raises ValueError.
- learner_view(spec) is all the learner ever sees of a spec before grading: no steps, expected values,
  tolerances, rubric, reference solution or hints. learner_solution(spec) is the reference solution as shown once
  it opens, with code-computed values where the model wrote step names.
- check_input(spec, text, numbers, files) raises InputProblem (no attempt is recorded) for an unparseable number,
  a fraction typed into a % field, or a missing required part (each required upload slot needs a file of its own);
  otherwise it returns the code-checked numbers.
- Learner content reaches the grader only as document blocks and images, never in the instruction text.
- grade(...) returns the AssignmentGradeResult and the raw model output (None when the spec has no rubric and no
  call was made). A "met" verdict counts only if its source exists, fits the criterion's evidence kind (an upload
  criterion is never met by text, a text criterion never by a photo) and, for a text-bearing source, its quote is
  a verbatim span of that source (whitespace-free, case, NFKC and curly-quote insensitive, >= 8 characters).
  Pass: score >= PASS_SCORE, every critical required criterion and numeric field met, no misconception met.
"""

import base64
import json
import math
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from edu import llm, numeric

PASS_SCORE = 0.7
MIN_QUOTE_CHARS = 8
Level = Literal["apply", "project"]
UploadKind = Literal["image", "pdf", "spreadsheet", "text"]
_PROMPTS = Path(__file__).parent / "prompts"
_SPEC_SYSTEM = (_PROMPTS / "assignment.md").read_text()
_GRADE_SYSTEM = (_PROMPTS / "grade_assignment.md").read_text()
_BLIND_SYSTEM = (
    "You are checking a practice assignment before a learner sees it. Answer each numeric field from the task and "
    "data given, in the unit the field asks for. Return only the numbers."
)


# ---------------------------------------------------------------- the spec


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
    level: Level                         # apply: a worked problem; project: do something real and submit it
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
        if (not math.isfinite(f.rel_tol) or not math.isfinite(f.abs_tol)
                or not (0 <= f.rel_tol <= 0.1) or f.abs_tol < 0 or (f.rel_tol == 0 and f.abs_tol == 0)):
            problems.append(f"numeric field {f.id}: rel_tol must be in [0, 0.1], abs_tol finite and >= 0, not both 0")
    for u in spec.uploads:
        if not u.kinds:
            problems.append(f"upload slot {u.id}: kinds must not be empty")
        if u.max_files < 1:
            problems.append(f"upload slot {u.id}: max_files must be >= 1")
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


def expected_values(spec: AssignmentSpec) -> dict[str, float]:
    """The code-computed answer of every numeric field, by field id."""
    ref = reference_values(spec)
    return {f.id: numeric.evaluate(f.expected_expr, ref) for f in spec.numeric_fields}


def learner_view(spec: AssignmentSpec) -> dict:
    """What the UI shows before grading. No rubric either: generated criteria descriptions state the answer."""
    return {
        "title": spec.title, "level": spec.level, "task": spec.task, "why_it_matters": spec.why_it_matters,
        "estimated_minutes": spec.estimated_minutes, "materials": spec.materials,
        "data": [d.model_dump() for d in spec.data], "provided_files": [f.model_dump() for f in spec.provided_files],
        "numeric_fields": [{"id": f.id, "label": f.label, "unit": f.unit} for f in spec.numeric_fields],
        "text_prompt": spec.text_prompt, "text_required": spec.text_required,
        "uploads": [u.model_dump() for u in spec.uploads],
    }


def learner_solution(spec: AssignmentSpec) -> str:
    """The reference solution as the learner sees it. The model names computed values instead of working them out;
    every backticked data or step name, and every bare data or step name that has an underscore, becomes its
    code-computed value. Bare one-word names ("by", "years", "mx") are left as written, because they can be
    ordinary words. The value carries its unit, so a unit the model wrote after the name ("shrinks by shrink_long
    mm") is dropped rather than printed twice."""
    values = reference_values(spec)
    if not values:
        return spec.reference_solution
    units = {d.name: d.unit for d in spec.data} | {s.name: s.unit for s in spec.steps}
    all_names = "|".join(sorted(map(re.escape, values), key=len, reverse=True))
    bare_keys = [name for name in values if "_" in name]
    parts = [rf"`(?P<bt>{all_names})`"]
    if bare_keys:
        bare_names = "|".join(sorted(map(re.escape, bare_keys), key=len, reverse=True))
        parts.append(rf"\b(?P<bare>{bare_names})\b")
    name_pat = "(?:" + "|".join(parts) + ")"
    written = "|".join(sorted({re.escape(u) for u in units.values() if u}, key=len, reverse=True))
    unit_after = rf"(?P<unit> ?(?:{written})(?!\w))?" if written else "(?P<unit>)"

    def shown(m: re.Match) -> str:
        """As the task panel's formatValue shows a value: a fraction as a percent, else 6 significant digits with
        thousands separators (preserving scientific notation for small non-zero values) and the unit ("$" escaped
        for its markdown renderer), a multiple as "2.5x", a percent as "21.4%", and a ratio as the bare number."""
        name = m.group("bt") or m.groupdict().get("bare")
        assert name is not None
        after = m.group("unit") or ""
        if after.strip() == units[name]:
            after = ""
        v = values[name]
        if units[name] == "fraction":
            return f"{v * 100:.6g}%{after}"
        if v == 0:
            digits = "0"
        elif abs(v) < 1e-4 or abs(v) >= 1e15:
            digits = f"{v:.6g}"
        else:
            rounded = float(f"{v:.6g}")
            digits = f"{rounded:,.9f}".rstrip("0").rstrip(".")
        if units[name] == "x":
            return f"{digits}x{after}"
        if units[name] == "%":
            return f"{digits}%{after}"
        unit = "" if units[name] == "ratio" else units[name].replace("$", r"\$")
        return (f"{digits} {unit}" if unit else digits) + after

    return re.sub(rf"{name_pat}{unit_after}", shown, spec.reference_solution)


# ---------------------------------------------------------------- generation


class BlindAnswer(BaseModel):
    id: str
    value: float


class BlindSolution(BaseModel):
    answers: list[BlindAnswer]


def _spec_prompt(context: dict, plan: dict, level: Level) -> str:
    node = {"title": context["node"]["title"], "summary": context["node"]["summary"], "tier": context["tier"],
            "path": " > ".join(p["title"] for p in context["path"])}
    lesson = {"title": plan["title"], "learning_goals": plan["learning_goals"],
              "misconceptions": plan["misconceptions"], "final_question": plan["final_question"]["question"]}
    learner = "\n".join(f"- {c}" for c in context["learner_context"])
    if context["request"]:
        learner += f"\nWhat the learner typed when adding this topic: {context['request']}"
    return (
        f"# Node\n{json.dumps(node, indent=1)}\n\n# Lesson\n{json.dumps(lesson, indent=1)}\n\n"
        f"# Level to write\n{level}\n\n# Learner context\n{learner.strip() or '(none given)'}\n"
    )


async def blind_check(spec: AssignmentSpec, lesson_id: str | None = None) -> tuple[list[str], BlindSolution | None]:
    """Mismatches between an independent solve of the learner-visible task and the code-computed answer key.
    The prompt asks for numbers only: asking for working was refused 3/3 by a reasoning-extraction safeguard."""
    if not spec.numeric_fields:
        return [], None
    sol = await llm.structured(label="assignment_blind", system=_BLIND_SYSTEM, schema=BlindSolution, effort="medium",
                               prompt=json.dumps(learner_view(spec), indent=1), lesson_id=lesson_id)
    got = {a.id: a.value for a in sol.answers}
    expected = expected_values(spec)
    problems = []
    for f in spec.numeric_fields:
        v = got.get(f.id)
        if v is None or not math.isclose(v, expected[f.id], rel_tol=f.rel_tol, abs_tol=f.abs_tol):
            problems.append(f"{f.id} ({f.label}): an independent solve of the task got {v}, "
                            f"the steps give {expected[f.id]:.6g}")
    return problems, sol


async def make_spec(context: dict, plan: dict, level: Level, stem: Path,
                    lesson_id: str | None = None) -> AssignmentSpec:
    """Generate, check and persist one task for a concept lesson (see the module docstring). `context` is the
    lesson context (edu.store.lesson_context) and `plan` the lesson's plan.json."""

    def save(suffix: str, value: object) -> None:
        target = Path(f"{stem}{suffix}")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.name}.tmp")
        tmp.write_text(json.dumps(value, indent=1))
        os.replace(tmp, target)

    prompt = _spec_prompt(context, plan, level)
    spec = await llm.structured(label="assignment", system=_SPEC_SYSTEM, prompt=prompt, schema=AssignmentSpec,
                                effort="high", lesson_id=lesson_id)
    save(".draft.json", spec.model_dump())
    problems: dict[str, list[str] | None] = {"validation": validate_spec(spec), "after_fix": None, "blind": None}
    save(".problems.json", problems)
    if problems["validation"]:
        spec = await llm.structured(
            label="assignment_fix", system=_SPEC_SYSTEM, schema=AssignmentSpec, effort="medium", lesson_id=lesson_id,
            prompt=prompt + f"\n# Your previous spec\n{spec.model_dump_json(indent=1)}\n\n# Problems found by code\n"
            + "\n".join(f"- {p}" for p in problems["validation"]) + "\n\nReturn the corrected spec.",
        )
        problems["after_fix"] = validate_spec(spec)
        save(".problems.json", problems)
        if problems["after_fix"]:
            raise ValueError(f"the {level} task is still invalid after a fix-up: {'; '.join(problems['after_fix'])}")
    problems["blind"], solution = await blind_check(spec, lesson_id)
    save(".problems.json", problems)
    save(".blind.json", None if solution is None else solution.model_dump())
    if problems["blind"]:
        raise ValueError(f"the {level} task's answer key failed the blind check: {'; '.join(problems['blind'])}")
    save(".json", spec.model_dump())
    return spec


# ---------------------------------------------------------------- grading


class AssignmentVerdict(BaseModel):
    id: str
    verdict: Literal["met", "not_met", "unclear"]
    source: str            # "text" | "<upload file id>" (e.g. "f1") | ""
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


class InputProblem(ValueError):
    """The submission cannot be graded as entered (unparseable number, missing required part); nothing is recorded."""


_PUNCT = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                        "−": "-", "­": None})


def _norm(s: str) -> str:
    """Compare quotes without whitespace: PDF text layers break words at line ends ("doll ars"), and NFKC folds
    ligatures (the "fi" ligature -> "fi"). Case, curly quotes and dashes are folded too."""
    return "".join(unicodedata.normalize("NFKC", s).casefold().translate(_PUNCT).split())


def check_numbers(spec: AssignmentSpec, numbers: dict[str, str]) -> list[GradedItem]:
    expected = expected_values(spec)
    items, problems = [], []
    for f in spec.numeric_fields:
        raw = numbers.get(f.id, "").strip()
        if not raw:
            verdict, why = "not_met", "No number was entered."
        else:
            r = numeric.check_value(raw, expected[f.id], f.unit, f.rel_tol, f.abs_tol)
            if r["status"] in ("unparseable", "format"):
                problems.append(f"{f.label}: {r['message']}")
                continue
            verdict = "met" if r["status"] == "correct" else "not_met"
            why = "Within tolerance." if verdict == "met" else "Outside tolerance."
        items.append(GradedItem(id=f.id, kind="numeric", description=f"{f.label} ({f.unit})", verdict=verdict,
                                source="numbers", evidence=raw, rationale=why, counted=True, checked_by="code"))
    if problems:
        raise InputProblem("; ".join(problems))
    return items


def check_input(spec: AssignmentSpec, text: str, numbers: dict[str, str], files: list[dict]) -> list[GradedItem]:
    """The code-checked numbers, or InputProblem when the submission cannot be graded as entered."""
    number_items = check_numbers(spec, numbers)
    # Each required slot needs a file of its own, of a kind it takes. Files carry no slot, so this is a bipartite
    # matching by augmenting paths: neither the order of the files nor a file that fits two slots decides it.
    required = [u for u in spec.uploads if u.required]
    holder: dict[int, int] = {}  # file index -> the required slot it fills

    def fill(slot: int, tried: set[int]) -> bool:
        for n, f in enumerate(files):
            if n not in tried and f["kind"] in required[slot].kinds:
                tried.add(n)
                if n not in holder or fill(holder[n], tried):
                    holder[n] = slot
                    return True
        return False

    missing = [u.label for slot, u in enumerate(required) if not fill(slot, set())]
    if spec.text_required and not text.strip():
        missing.append("the written part")
    if missing:
        raise InputProblem("Missing: " + ", ".join(missing))
    return number_items


def _text_block(text: str, title: str) -> dict:
    return {"type": "document", "title": title, "source": {"type": "text", "media_type": "text/plain", "data": text}}


def _attachments(files: list[dict], files_dir: Path) -> list[dict]:
    blocks = []
    for f in files:
        title = f'{f["file_id"]}: {f["display_name"]}'  # the learner's file name, only ever as a document's title
        path = files_dir / f["file"]
        if f["kind"] == "image":
            blocks.append({"type": "text", "text": f"[{f['file_id']}] (photo or image uploaded by the learner)"})
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": f["media_type"],
                                                       "data": base64.b64encode(path.read_bytes()).decode()}})
        elif f["kind"] == "pdf":
            blocks.append({"type": "document", "title": title,
                           "source": {"type": "base64", "media_type": "application/pdf",
                                      "data": base64.b64encode(path.read_bytes()).decode()}})
        else:
            kind = "spreadsheet rendered as text: one line per row, each cell as coordinate: value, formulas as " \
                   "'=formula -> cached value'" if f["kind"] == "spreadsheet" else "text file"
            blocks.append(_text_block((files_dir / f["text_file"]).read_text(), f"{title} ({kind})"))
    return blocks


def _grade_prompt(spec: AssignmentSpec, number_items: list[GradedItem], files: list[dict], has_text: bool) -> str:
    """The instruction text. Nothing the learner typed or named goes in it: each number as code parsed it, each
    file by id and kind (its name is a document title, and the written answer a document)."""
    ref = reference_values(spec)
    expected = expected_values(spec)
    data = "\n".join(f"- {d.label} = {d.value:g} {d.unit}".rstrip() for d in spec.data)
    steps = "\n".join(f"- {s.label}: {s.name} = {s.expr} = {ref[s.name]:.6g} {s.unit}".rstrip() for s in spec.steps)
    nums = "\n".join(
        f"- {i.id} {i.description}: learner entered "
        f"{numeric.parse_number(i.evidence)[0] if i.evidence else 'nothing'}; expected {expected[i.id]:.6g}; "
        f"{'correct' if i.verdict == 'met' else 'WRONG' if i.evidence else 'missing'}"
        for i in number_items
    ) or "(none)"
    crit = "\n".join(
        f"- {c.id} ({c.kind}{', critical' if c.critical else ''}, evidence: {c.evidence}): {c.description}"
        for c in spec.rubric
    )
    subm = ["- `text`: the learner's written answer (document titled learner_text)" if has_text
            else "- no written answer"]
    subm += [f"- `{f['file_id']}`: {f['kind']}" for f in files]
    return (
        f"# Assignment: {spec.title} ({spec.level})\n\n## Task given to the learner\n{spec.task}\n\n"
        f"Written part asked for: {spec.text_prompt or '(none)'}\n\n## Data given\n{data or '(none)'}\n\n"
        f"## Reference computation (computed by code from the data; exact)\n{steps or '(none)'}\n\n"
        f"## Reference solution (one correct approach, not the only one)\n{spec.reference_solution}\n\n"
        f"## Code-checked numeric answers (final)\n{nums}\n\n## The submission\n" + "\n".join(subm) + "\n\n"
        f"## Criteria (one verdict per id, in this order)\n{crit}\n"
    )


def apply_checks(spec: AssignmentSpec, output: AssignmentGradeOutput, text: str, files: list[dict],
                 files_dir: Path) -> list[GradedItem]:
    """A verdict counts only if its source exists, fits the criterion's evidence kind, and (for text-bearing
    sources) its quote is a verbatim span of that source."""
    texts = {"text": _norm(text)} if text.strip() else {}
    visual = set()
    for f in files:
        if f["kind"] == "image" or (f["kind"] == "pdf" and f.get("text_chars", 0) == 0):
            visual.add(f["file_id"])
        else:
            texts[f["file_id"]] = _norm((files_dir / f["text_file"]).read_text())
    by_id = {v.id: v for v in output.verdicts}
    items = []
    for c in spec.rubric:
        v = by_id.get(c.id)
        if v is None:
            items.append(GradedItem(id=c.id, kind=c.kind, description=c.description, verdict="unclear", source="",
                                    evidence="", rationale="The grader returned no verdict.", counted=False,
                                    checked_by="model"))
            continue
        counted = True
        if v.verdict == "met":
            src = v.source.strip()
            if src in texts:
                quote = _norm(v.evidence_quote)
                counted = len(quote) >= MIN_QUOTE_CHARS and quote in texts[src]
                if c.evidence == "upload" and src == "text":
                    counted = False
            elif src in visual:
                counted = c.evidence != "text"
            else:
                counted = False
        items.append(GradedItem(id=c.id, kind=c.kind, description=c.description, verdict=v.verdict, source=v.source,
                                evidence=v.evidence_quote, rationale=v.rationale, counted=counted, checked_by="model"))
    return items


def score(spec: AssignmentSpec, items: list[GradedItem]) -> tuple[float, bool]:
    weights = {c.id: c.weight for c in spec.rubric} | {f.id: f.weight for f in spec.numeric_fields}
    # a misconception marked critical is a serious error, not a part the answer must contain: any met one blocks the pass
    critical = ({c.id for c in spec.rubric if c.critical and c.kind == "required"}
                | {f.id for f in spec.numeric_fields if f.critical})
    met = {i.id for i in items if i.verdict == "met" and i.counted}
    required = [i.id for i in items if i.kind in ("required", "numeric")]
    total = sum(weights[i] for i in required)
    value = sum(weights[i] for i in required if i in met) / total if total else 0.0
    passed = (value >= PASS_SCORE and all(i in met for i in critical)
              and not any(i.kind == "misconception" and i.id in met for i in items))
    return round(value, 4), passed


async def grade(spec: AssignmentSpec, *, text: str, numbers: dict[str, str], files: list[dict],
                files_dir: Path) -> tuple[AssignmentGradeResult, AssignmentGradeOutput | None]:
    """`files`: [{file_id, display_name, kind, media_type, file, text_file, text_chars}], paths under files_dir."""
    t0 = time.monotonic()
    number_items = check_input(spec, text, numbers, files)
    output = None
    if not spec.rubric:
        items, feedback, next_step, notes, flagged = number_items, "", "", [], False
    else:
        attachments = _attachments(files, files_dir)
        if text.strip():
            attachments.append(_text_block(text, "learner_text"))
        output = await llm.structured(
            label="grade_assignment", system=_GRADE_SYSTEM, schema=AssignmentGradeOutput, effort="medium",
            prompt=_grade_prompt(spec, number_items, files, bool(text.strip())), attachments=attachments,
            timeout_s=300, interactive=True,
        )
        items = number_items + apply_checks(spec, output, text, files, files_dir)
        feedback, next_step, notes, flagged = output.feedback, output.next_step, output.submission_notes, output.addressed_to_grader
    value, passed = score(spec, items)
    return AssignmentGradeResult(score=value, passed=passed, items=items, feedback=feedback, next_step=next_step,
                                 submission_notes=notes, addressed_to_grader=flagged, model_called=output is not None,
                                 seconds=round(time.monotonic() - t0, 2)), output
