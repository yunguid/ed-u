"""Code-side grading checks on fabricated grader outputs (no Claude calls), re-scoring of the saved trial outputs
so a change to the checks shows up as a changed verdict, and task generation with a fake `edu.llm.structured`."""

import asyncio
import json
from pathlib import Path

import pytest

from edu.assignments import (AssignmentGradeOutput, AssignmentSpec, AssignmentVerdict, GradedItem, InputProblem, Step,
                             UploadSlot, apply_checks, check_input, check_numbers, grade, learner_solution, score)

TRIALS = Path(__file__).resolve().parent / "fixtures" / "uploads" / "trials"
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


def test_a_matched_misconception_blocks_the_pass(tmp_path):
    text = "Equity takes every dollar of growth because the debt is fixed. IRR is just MOIC minus one over five."
    nums = check_numbers(LBO, {"exit_equity": "524.3", "moic": "2.62", "irr_pct": "21.26",
                               "ebitda_growth_value": "201.3", "delev_share_pct": "37.9"})

    def grader(simple_irr: str):
        return out(*[(c.id, "met", "text", "Equity takes every dollar of growth") for c in LBO.rubric
                     if c.kind == "required"],
                   ("mc_ev_moic", "not_met", "", ""), ("mc_debt_not_subtracted", "not_met", "", ""),
                   ("mc_simple_irr", simple_irr, "text" if simple_irr == "met" else "", "IRR is just MOIC minus one"))

    assert score(LBO, nums + apply_checks(LBO, grader("not_met"), text, [], tmp_path)) == (1.0, True)
    assert score(LBO, nums + apply_checks(LBO, grader("met"), text, [], tmp_path)) == (1.0, False)


def test_a_misconception_marked_critical_blocks_the_pass_only_when_met(tmp_path):
    # generated specs mark a serious misconception critical (the E2E run's "80 °C and glue stick first"); a pass must
    # not require the learner to hold it
    spec = LBO.model_copy(deep=True)
    next(c for c in spec.rubric if c.id == "mc_simple_irr").critical = True
    text = "Equity takes every dollar of growth because the debt is fixed. IRR is just MOIC minus one over five."
    nums = check_numbers(spec, {"exit_equity": "524.3", "moic": "2.62", "irr_pct": "21.26",
                                "ebitda_growth_value": "201.3", "delev_share_pct": "37.9"})

    def grader(simple_irr: str):
        return out(*[(c.id, "met", "text", "Equity takes every dollar of growth") for c in spec.rubric
                     if c.kind == "required"],
                   ("mc_ev_moic", "not_met", "", ""), ("mc_debt_not_subtracted", "not_met", "", ""),
                   ("mc_simple_irr", simple_irr, "text" if simple_irr == "met" else "", "IRR is just MOIC minus one"))

    assert score(spec, nums + apply_checks(spec, grader("not_met"), text, [], tmp_path)) == (1.0, True)
    assert score(spec, nums + apply_checks(spec, grader("met"), text, [], tmp_path)) == (1.0, False)


PHOTO_NUMBERS = {"x_bottom": "12.2", "slope": "-2.5", "h1a": "8.60", "h1b": "9.49", "h2a": "7.62"}


@pytest.mark.parametrize("slots, sent, missing", [
    ([("Photo of the print", ["image"]), ("PDF export of the slicer settings", ["pdf"])], ["image"],
     "PDF export of the slicer settings"),
    ([("Photo of the front", ["image"]), ("Photo of the back", ["image"])], ["image"], "Photo of the back"),
    ([("Photo of the front", ["image"]), ("Photo of the back", ["image"])], ["image", "image"], None),
    ([("A photo or a PDF", ["image", "pdf"]), ("The PDF", ["pdf"])], ["pdf", "image"], None),
], ids=["pdf-slot-empty", "one-photo-two-slots", "two-photos", "files-in-any-order"])
def test_each_required_upload_slot_needs_its_own_file(slots, sent, missing):
    spec = PHOTO.model_copy(update={"uploads": [UploadSlot(id=f"u{n}", label=label, kinds=kinds, required=True,
                                                           max_files=1) for n, (label, kinds) in enumerate(slots, 1)]})
    files = [{"file_id": f"f{n}", "kind": kind} for n, kind in enumerate(sent, 1)]
    if missing is None:
        assert len(check_input(spec, "My construction.", PHOTO_NUMBERS, files)) == len(PHOTO.numeric_fields)
    else:
        with pytest.raises(InputProblem, match=f"^Missing: {missing}$"):
            check_input(spec, "My construction.", PHOTO_NUMBERS, files)


def test_the_learners_reference_solution_shows_values_where_the_model_wrote_names():
    photo = learner_solution(PHOTO)
    assert "so 0.4 = 4/10" in photo                                       # slope_ab, a unitless step
    assert "the border meets the bottom edge at 12.2 cm." in photo       # x_cross_bottom
    assert "(mx, my) = (9, 8)" in photo       # one-word names can be ordinary words ("by", "years"): left as written
    lbo = learner_solution(LBO)
    assert "Entry EV = 10.0x × 50 = 500 \\$m." in lbo                     # "$" escaped for the markdown renderer
    assert "Deleveraging supplies 37.9433% of the gain" in lbo           # a fraction, shown as a percent
    memo = learner_solution(AssignmentSpec.model_validate_json((TRIALS / "specs/memo.json").read_text()))
    assert "standard deduction (133,900 USD)" in memo and "over 35 years at 7%" in memo      # `taxable_income`
    for spec, shown in ((LBO, lbo), (PHOTO, photo)):
        names = [*(d.name for d in spec.data), *(s.name for s in spec.steps)]
        assert [n for n in names if "_" in n and n in shown] == []


def test_a_ratio_is_shown_as_a_bare_number_and_a_multiple_as_a_number_with_x():
    # units the E2E Apply spec used ("ratio") and the LBO spec uses ("x"): "gives 2.142 ratio" read as a unit
    spec = LBO.model_copy(update={
        "steps": [*LBO.steps, Step(name="paydown_share", label="Paydown over entry debt",
                                   expr="cumulative_paydown / entry_debt", unit="ratio")],
        "reference_solution": "The fund enters at entry_multiple and repays paydown_share of its debt.",
    })
    assert learner_solution(spec) == "The fund enters at 10x and repays 0.410219 of its debt."


def test_a_unit_the_model_wrote_after_a_name_is_not_printed_twice():
    # a real Apply spec wrote "shrinks by shrink_tray_window mm" and "about reduction_pct % less"
    spec = LBO.model_copy(update={"reference_solution": "Debt falls to exit_debt $m, a share of deleveraging_share "
                                                        "of the gain, and the equity grows to exit_equity."})
    assert learner_solution(spec) == ("Debt falls to 176.934 \\$m, a share of 37.9433% of the gain, and the equity "
                                      "grows to 524.342 \\$m.")


def test_percent_entered_as_fraction_is_an_input_problem_not_a_wrong_answer():
    with pytest.raises(InputProblem, match="percent"):
        check_numbers(LBO, {"irr_pct": "0.2126"})


def test_numbers_only_spec_never_calls_the_model(tmp_path):
    spec = LBO.model_copy(update={"rubric": [], "text_required": False})
    result, raw = asyncio.run(grade(spec, text="", numbers={"exit_equity": "524.3", "moic": "2.62",
                                                            "irr_pct": "21.26", "ebitda_growth_value": "201.3",
                                                            "delev_share_pct": "37.9"},
                                    files=[], files_dir=tmp_path))
    assert result.passed and not result.model_called and raw is None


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


CONTEXT = {"node": {"id": 7, "title": "LBO returns", "summary": "Equity bridge, MOIC and IRR.", "difficulty": 2},
           "lesson_kind": "concept", "tier": "basics", "path": [{"id": 1, "title": "Finance", "summary": ""}],
           "learner_context": ["follows deals at work"], "request": "I'm learning private equity",
           "children": [], "siblings": [], "builds_on": [], "built_on_by": [], "related": []}
PLAN = {"title": "What a leveraged buyout is", "learning_goals": ["Build the equity bridge"],
        "misconceptions": ["MOIC is computed on enterprise value"], "final_question": {"question": "Why 2-3x?"}}


class FakeLLM:
    """edu.llm.structured returning queued outputs per label; records each call's label and prompt."""

    def __init__(self, monkeypatch, **outputs):
        self.outputs = {label: list(v) for label, v in outputs.items()}
        self.calls: list[tuple[str, str]] = []
        monkeypatch.setattr("edu.llm.structured", self.structured)

    async def structured(self, *, label, prompt, schema, **_):
        self.calls.append((label, prompt))
        return schema.model_validate(self.outputs[label].pop(0))


def blind(spec: AssignmentSpec, **wrong) -> dict:
    from edu.assignments import expected_values
    return {"answers": [{"id": k, "value": wrong.get(k, v)} for k, v in expected_values(spec).items()]}


def test_make_spec_fixes_invalid_output_once_then_blind_checks_and_persists(tmp_path, monkeypatch):
    from edu.assignments import make_spec
    broken = LBO.model_copy(update={"steps": [*LBO.steps[:-1], LBO.steps[-1].model_copy(update={"expr": "nope"})]})
    llm = FakeLLM(monkeypatch, assignment=[broken.model_dump()], assignment_fix=[LBO.model_dump()],
                  assignment_blind=[blind(LBO)])
    spec = asyncio.run(make_spec(CONTEXT, PLAN, "apply", tmp_path / "spec"))
    assert spec == LBO
    assert [label for label, _ in llm.calls] == ["assignment", "assignment_fix", "assignment_blind"]
    prompt = llm.calls[0][1]
    assert "- follows deals at work" in prompt and "I'm learning private equity" in prompt and "Finance" in prompt
    assert "unknown name 'nope'" in llm.calls[1][1]                      # the fix-up is told what code found
    assert "reference_solution" not in llm.calls[2][1] and "expected_expr" not in llm.calls[2][1]  # blind: learner view
    problems = json.loads((tmp_path / "spec.problems.json").read_text())
    assert problems["validation"] and problems["after_fix"] == [] and problems["blind"] == []
    assert AssignmentSpec.model_validate_json((tmp_path / "spec.draft.json").read_text()) == broken
    assert AssignmentSpec.model_validate_json((tmp_path / "spec.json").read_text()) == LBO


def test_make_spec_refuses_a_task_whose_answer_key_fails_the_blind_solve(tmp_path, monkeypatch):
    from edu.assignments import make_spec
    FakeLLM(monkeypatch, assignment=[LBO.model_dump()], assignment_blind=[blind(LBO, moic=2.0)])
    with pytest.raises(ValueError, match="blind check: moic"):
        asyncio.run(make_spec(CONTEXT, PLAN, "apply", tmp_path / "spec"))
    assert not (tmp_path / "spec.json").exists()
    assert json.loads((tmp_path / "spec.problems.json").read_text())["blind"][0].startswith("moic (MOIC)")


def test_a_rubric_only_task_skips_the_blind_solve(tmp_path, monkeypatch):
    from edu.assignments import make_spec
    rubric_only = LBO.model_copy(update={"data": [], "steps": [], "numeric_fields": []})
    llm = FakeLLM(monkeypatch, assignment=[rubric_only.model_dump()])
    assert asyncio.run(make_spec(CONTEXT, PLAN, "apply", tmp_path / "spec")) == rubric_only
    assert [label for label, _ in llm.calls] == ["assignment"]
    assert json.loads((tmp_path / "spec.blind.json").read_text()) is None


def test_the_learner_view_carries_no_part_of_the_answer_key():
    from edu.assignments import expected_values, learner_view
    view = json.dumps(learner_view(LBO))
    for secret in [LBO.reference_solution, *LBO.hints, *(c.description for c in LBO.rubric),
                   *(s.expr for s in LBO.steps if " " in s.expr)]:
        assert secret not in view
    assert all(f"{v:.4g}" not in view for v in expected_values(LBO).values())
