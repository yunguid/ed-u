"""Grade a submission: numbers by code first, then (only if the rubric needs it) one Claude call over the text,
photos and files, then code-side checks on every verdict."""

import time
import unicodedata
from pathlib import Path

from edu_assign import llm2, numeric
from edu_assign.schemas import (AssignmentGradeOutput, AssignmentGradeResult, AssignmentSpec, GradedItem,
                                reference_values)

SYSTEM = (Path(__file__).parent / "prompts" / "grade_assignment.md").read_text()
PASS_SCORE = 0.7


class InputProblem(ValueError):
    """The submission cannot be graded as entered (unparseable number, missing required part); nothing is recorded."""


_PUNCT = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                        "\u2212": "-", "\u00ad": None})
MIN_QUOTE_CHARS = 8


def _norm(s: str) -> str:
    """Compare quotes without whitespace: PDF text layers break words at line ends ("doll ars"), and NFKC folds
    ligatures (the "fi" ligature -> "fi"). Case, curly quotes and dashes are folded too."""
    return "".join(unicodedata.normalize("NFKC", s).casefold().translate(_PUNCT).split())


def check_numbers(spec: AssignmentSpec, numbers: dict[str, str]) -> list[GradedItem]:
    ref = reference_values(spec)
    items, problems = [], []
    for f in spec.numeric_fields:
        raw = numbers.get(f.id, "").strip()
        expected = numeric.evaluate(f.expected_expr, ref)
        if not raw:
            verdict, why = "not_met", "No number was entered."
        else:
            r = numeric.check_value(raw, expected, f.unit, f.rel_tol, f.abs_tol)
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


def _attachments(files: list[dict], files_dir: Path) -> list[dict]:
    blocks = []
    for f in files:
        title = f'{f["file_id"]}: {f["display_name"]}'
        path = files_dir / f["file"]
        if f["kind"] == "image":
            blocks.append({"type": "text", "text": f"[{title}] (photo or image uploaded by the learner)"})
            blocks.append(llm2.image_block(path, f["media_type"]))
        elif f["kind"] == "pdf":
            blocks.append(llm2.pdf_block(path, title))
        else:
            kind = "spreadsheet rendered as text: one line per row, each cell as coordinate: value, formulas as " \
                   "'=formula -> cached value'" if f["kind"] == "spreadsheet" else "text file"
            blocks.append(llm2.text_block(path.read_text(), f"{title} ({kind})"))
    return blocks


def _prompt(spec: AssignmentSpec, number_items: list[GradedItem], files: list[dict], has_text: bool) -> str:
    ref = reference_values(spec)
    data = "\n".join(f"- {d.label} = {d.value:g} {d.unit}".rstrip() for d in spec.data)
    steps = "\n".join(f"- {s.label}: {s.name} = {s.expr} = {ref[s.name]:.6g} {s.unit}".rstrip() for s in spec.steps)
    nums = "\n".join(
        f"- {i.id} {i.description}: learner entered {i.evidence!r}; expected "
        f"{numeric.evaluate(next(f.expected_expr for f in spec.numeric_fields if f.id == i.id), ref):.6g}; "
        f"{'correct' if i.verdict == 'met' else 'WRONG' if i.evidence else 'missing'}"
        for i in number_items
    ) or "(none)"
    crit = "\n".join(
        f"- {c.id} ({c.kind}{', critical' if c.critical else ''}, evidence: {c.evidence}): {c.description}"
        for c in spec.rubric
    )
    subm = ["- `text`: the learner's written answer (document titled learner_text)" if has_text
            else "- no written answer"]
    subm += [f"- `{f['file_id']}`: {f['kind']} \"{f['display_name']}\"" for f in files]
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
    critical = {c.id for c in spec.rubric if c.critical} | {f.id for f in spec.numeric_fields if f.critical}
    met = {i.id for i in items if i.verdict == "met" and i.counted}
    required = [i.id for i in items if i.kind in ("required", "numeric")]
    total = sum(weights[i] for i in required)
    value = sum(weights[i] for i in required if i in met) / total if total else 0.0
    passed = (value >= PASS_SCORE and all(i in met for i in critical)
              and not any(i.kind == "misconception" and i.id in met for i in items))
    return round(value, 4), passed


async def grade(spec: AssignmentSpec, *, text: str, numbers: dict[str, str], files: list[dict],
                files_dir: Path) -> tuple[AssignmentGradeResult, dict | None, AssignmentGradeOutput | None]:
    t0 = time.monotonic()
    number_items = check_numbers(spec, numbers)
    missing = [u.label for u in spec.uploads if u.required and not files]
    if spec.text_required and not text.strip():
        missing.append("the written part")
    if missing:
        raise InputProblem("Missing: " + ", ".join(missing))
    record = output = None
    if not spec.rubric:
        items, feedback, next_step, notes, flagged = number_items, "", "", [], False
    else:
        attachments = _attachments(files, files_dir)
        if text.strip():
            attachments.append(llm2.text_block(text, "learner_text"))
        output, record = await llm2.structured(
            label="grade_assignment", system=SYSTEM, prompt=_prompt(spec, number_items, files, bool(text.strip())),
            schema=AssignmentGradeOutput, effort="medium", attachments=attachments, timeout_s=300, interactive=True,
        )
        items = number_items + apply_checks(spec, output, text, files, files_dir)
        feedback, next_step, notes, flagged = output.feedback, output.next_step, output.submission_notes, output.addressed_to_grader
    value, passed = score(spec, items)
    return AssignmentGradeResult(score=value, passed=passed, items=items, feedback=feedback, next_step=next_step,
                                 submission_notes=notes, addressed_to_grader=flagged, model_called=record is not None,
                                 seconds=round(time.monotonic() - t0, 2)), record, output
