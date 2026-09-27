"""Code-side grading checks on fabricated grader outputs (no Claude calls), plus re-scoring of the saved trial
outputs so a change to the checks shows up as a changed verdict."""

import asyncio
import json
from pathlib import Path

import pytest

from edu_assign.grade import InputProblem, apply_checks, check_numbers, grade, score
from edu_assign.schemas import AssignmentGradeOutput, AssignmentSpec, AssignmentVerdict, GradedItem

TRIALS = Path(__file__).resolve().parents[2] / "trials"
LBO = AssignmentSpec.model_validate_json((TRIALS / "specs/lbo.json").read_text())
PHOTO = AssignmentSpec.model_validate_json((TRIALS / "specs/photo.json").read_text())


def out(*verdicts):
    return AssignmentGradeOutput(verdicts=[AssignmentVerdict(id=i, verdict=v, source=s, evidence_quote=q, rationale="")
                                           for i, v, s, q in verdicts],
                                 submission_notes=[], addressed_to_grader=False, feedback="", next_step="")


def test_pdf_line_break_artifacts_do_not_discard_a_true_quote(tmp_path):
    (tmp_path / "f1.txt").write_text("which puts my last doll ars in the 24% federal bracket. ﬁnal")
    files = [{"file_id": "f1", "kind": "pdf", "text_file": "f1.txt", "text_chars": 60}]
    o = out(("bridge_components", "met", "f1", "my last dollars in the 24% federal"),
            ("leverage_amplification", "met", "f1", "federal bracket. final"),
            ("irr_compounding", "met", "f1", "the 25% federal"))
    items = {i.id: i for i in apply_checks(LBO, o, "", files, tmp_path)}
    assert items["bridge_components"].counted and items["leverage_amplification"].counted
    assert not items["irr_compounding"].counted          # not in the source


def test_upload_evidence_cannot_come_from_the_learners_text(tmp_path):
    text = "My arcs have equal radius and the line passes through M."
    files = [{"file_id": "f1", "kind": "image", "text_file": None}]
    o = out(("compass_construction", "met", "text", "My arcs have equal radius"),
            ("houses_and_detour_drawn", "met", "f9", "a photo that was never uploaded"),
            ("mirror_triangles", "met", "f1", "seen in the photo"),       # text criterion from a photo
            ("detour_argument", "met", "text", "the line passes through M"))
    items = {i.id: i for i in apply_checks(PHOTO, o, text, files, tmp_path)}
    assert [items[k].counted for k in ("compass_construction", "houses_and_detour_drawn", "mirror_triangles",
                                       "detour_argument")] == [False, False, False, True]


def test_short_quotes_do_not_count(tmp_path):
    o = out(("irr_compounding", "met", "text", "IRR"))
    items = {i.id: i for i in apply_checks(LBO, o, "IRR is compound", [], tmp_path)}
    assert not items["irr_compounding"].counted


def test_critical_numeric_field_gates_the_pass():
    nums = check_numbers(LBO, {"exit_equity": "524.3", "moic": "2.9", "irr_pct": "21.3", "ebitda_growth_value": "201.3",
                               "delev_share_pct": "37.9"})
    o = out(*[(c.id, "met" if c.kind == "required" else "not_met", "text", "x" * 10) for c in LBO.rubric])
    items = nums + apply_checks(LBO, o, "x" * 10, [], Path("."))
    value, passed = score(LBO, items)
    assert value >= 0.7 and not passed                    # moic is critical and wrong


def test_percent_entered_as_fraction_is_an_input_problem_not_a_wrong_answer():
    with pytest.raises(InputProblem, match="percent"):
        check_numbers(LBO, {"irr_pct": "0.2126"})


def test_numbers_only_spec_never_calls_the_model(tmp_path):
    spec = LBO.model_copy(update={"rubric": [], "text_required": False})
    result, record, raw = asyncio.run(grade(spec, text="", numbers={"exit_equity": "524.3", "moic": "2.62",
                                                                    "irr_pct": "21.26", "ebitda_growth_value": "201.3",
                                                                    "delev_share_pct": "37.9"},
                                            files=[], files_dir=tmp_path))
    assert result.passed and not result.model_called and record is None


@pytest.mark.parametrize("run", ["results_run1", "results"])
def test_saved_trial_outputs_rescore_to_the_same_verdicts(run):
    """Every saved real grader output, re-checked by the current code, gives the recorded score and pass."""
    summary = json.loads((TRIALS / run / "summary.json").read_text())
    for case in summary:
        d = TRIALS / run / case
        spec = AssignmentSpec.model_validate_json((TRIALS / "specs" / f"{case.split('_')[0]}.json").read_text())
        result = json.loads((d / "result.json").read_text())
        numeric = [GradedItem(**i) for i in result["items"] if i["kind"] == "numeric"]
        raw = AssignmentGradeOutput.model_validate_json((d / "raw_output.json").read_text())
        items = numeric + apply_checks(spec, raw, (d / "text.txt").read_text(),
                                       json.loads((d / "files.json").read_text()), d / "normalized")
        assert score(spec, items) == (result["score"], result["passed"]), case
        assert all(i.counted for i in items), case
