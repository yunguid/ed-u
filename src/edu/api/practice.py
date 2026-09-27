"""Practice ladder routes: POST /api/nodes/{id}/practice, GET /api/sets/{id}, POST /api/items/{id}/attempts,
GET /api/attempts/{id}, POST /api/items/{id}/hints and /solution.

- POST /api/nodes/{id}/practice {rung: advanced|assignment} starts a practice job that writes an Apply (advanced)
  or Project (assignment) task from the node's latest ready concept lesson (409 when there is none) and imports it
  as a new set; job result {set_id, node_id, rung}. Files: data/practice/<set_id>/spec{,.draft,.problems,.blind}.json.
- Attempts: mcq/prediction are graded at once; written answers are graded synchronously by edu.grading (a
  basics 'final' then decides the basics gate); both return {id, status, score, passed, grade, first, set_result}.
  An assignment answer is checked in code first (422 with a reason, and no attempt, for a bad number, a missing
  required part, an unknown field or upload, a file kind the task does not take, more than MAX_FILES files), then
  recorded and answered 202 {id, status: "grading", numbers: [{id, ok, expected?}]}; grading continues in the
  background on the interactive LLM semaphore and ends with an "attempt" event on the bus. A failed grading keeps
  the attempt as failed (502 for a synchronous one), logged at ERROR.
- What is served (decision 12): an assignment item's rubric, steps, raw grader output and per-criterion verdicts
  never are; its hints one at a time on request (hints_shown); its reference solution (assignments.learner_solution),
  and each field's expected value, once the learner passed it or asked for the solution after a graded attempt
  (later passes are assisted). Each attempt lists the uploads it sent (`files`).
  A lesson item's answer key is served after its first graded attempt.
"""

import asyncio
import json
import logging
import sqlite3
import uuid
from contextlib import closing
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from edu import assignments, config, db, store
from edu.api import Conn, Jobs, User
from edu.api.uploads import view as upload_view
from edu.assignments import AssignmentSpec, GradedItem
from edu.jobs import EventBus
from edu.llm import LLMError
from edu.schemas import AnswerKeyEntry, FinalQuestion

log = logging.getLogger(__name__)

router = APIRouter()

LEVEL = {"advanced": "apply", "assignment": "project"}
MAX_FILES = 8
_grading: set[asyncio.Task] = set()  # background gradings (a reference keeps each task alive until it ends)


class PracticeIn(BaseModel):
    rung: Literal["advanced", "assignment"]


class AnswerIn(BaseModel):
    choice: int | None = None
    text: str = ""
    numbers: dict[str, str] = {}


class AttemptIn(BaseModel):
    answer: AnswerIn
    upload_ids: list[str] = []
    via: Literal["voice", "typed"] = "typed"


@router.post("/api/nodes/{node_id}/practice")
async def request_practice(node_id: int, body: PracticeIn, conn: Conn, jobs: Jobs, user: User) -> dict[str, str]:
    if conn.execute("SELECT 1 FROM nodes WHERE id = ? AND user_id = ?", (node_id, user)).fetchone() is None:
        raise HTTPException(404, f"node {node_id} not found")
    lesson = conn.execute(
        "SELECT id FROM lessons WHERE node_id = ? AND kind = 'concept' AND status = 'ready'"
        " ORDER BY created_at DESC, rowid DESC LIMIT 1", (node_id,),
    ).fetchone()
    if lesson is None:
        raise HTTPException(409, "Apply and Project tasks are written from a ready concept lesson; this topic has none")
    lesson_id, set_id, rung = lesson["id"], uuid.uuid4().hex[:12], body.rung

    async def work() -> dict:
        with closing(db.connect()) as c:
            context = store.lesson_context(c, user, node_id)
        plan = json.loads((config.LESSONS_DIR / lesson_id / "plan.json").read_text())
        folder = config.PRACTICE_DIR / set_id
        folder.mkdir(parents=True)
        spec = await assignments.make_spec(context, plan, LEVEL[rung], folder / "spec", lesson_id)
        with closing(db.connect()) as c:
            store.import_assignment_set(c, user, node_id, set_id, rung, spec.model_dump(),
                                        assignments.learner_view(spec))
        return {"set_id": set_id, "node_id": node_id, "rung": rung}

    return {"job_id": jobs.start("practice", "practice", work, node_id=node_id)}


@router.get("/api/sets/{set_id}")
async def read_set(set_id: str, conn: Conn, user: User) -> dict[str, Any]:
    row = conn.execute(
        "SELECT ps.* FROM practice_sets ps JOIN nodes n ON n.id = ps.node_id AND n.user_id = ? WHERE ps.id = ?",
        (user, set_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"set {set_id} not found")
    items = conn.execute("SELECT * FROM practice_items WHERE set_id = ? ORDER BY ord", (set_id,)).fetchall()
    return {**{k: row[k] for k in ("id", "node_id", "rung", "lesson_id")},
            "items": [_item_view(conn, user, i) for i in items], "result": _set_result(conn, user, set_id)}


@router.post("/api/items/{item_id}/attempts")
async def submit_attempt(item_id: int, body: AttemptIn, conn: Conn, jobs: Jobs, user: User) -> Any:
    item = _item(conn, user, item_id)
    answer = body.answer
    if item["kind"] in ("mcq", "prediction"):
        key = AnswerKeyEntry.model_validate_json(item["answer_key"])
        if answer.choice is None or not 0 <= answer.choice < len(key.feedback):
            raise HTTPException(422, f"choice must be between 0 and {len(key.feedback) - 1}")
        correct = answer.choice == key.correct_choice
        grade = {"correct_choice": key.correct_choice, "feedback": key.feedback}
        attempt_id, first = store.record_graded_attempt(conn, user, item_id, {"choice": answer.choice},
                                                        float(correct), correct, grade)
        return {"id": attempt_id, "status": "graded", "score": float(correct), "passed": correct, "grade": grade,
                "first": first, "set_result": _set_result(conn, user, item["set_id"])}
    if item["kind"] == "written":
        return await _grade_written(conn, user, item, answer.text.strip(), body.via)
    spec = AssignmentSpec.model_validate_json(item["answer_key"])
    files = _files(conn, user, spec, body.upload_ids)
    unknown = sorted(set(answer.numbers) - {f.id for f in spec.numeric_fields})
    if unknown:
        raise HTTPException(422, f"This task has no numeric field {', '.join(unknown)}.")
    try:
        number_items = assignments.check_input(spec, answer.text, answer.numbers, files)
    except assignments.InputProblem as e:
        raise HTTPException(422, str(e)) from None
    hints_seen = conn.execute("SELECT COUNT(*) FROM reveals WHERE item_id = ? AND user_id = ? AND what = 'hint'",
                              (item_id, user)).fetchone()[0]
    attempt_id = store.start_attempt(conn, user, item_id,
                                     {"text": answer.text, "numbers": answer.numbers, "uploads": body.upload_ids},
                                     {"via": body.via, "hints_seen": hints_seen})
    task = asyncio.create_task(_grade_assignment(jobs.bus, user, attempt_id, item, spec, answer, files))
    _grading.add(task)
    task.add_done_callback(_grading.discard)
    numbers = _numbers(spec, number_items, _solution_open(conn, user, item_id))
    return JSONResponse({"id": attempt_id, "status": "grading", "numbers": numbers}, status_code=202)


@router.get("/api/attempts/{attempt_id}")
async def read_attempt(attempt_id: int, conn: Conn, user: User) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user)).fetchone()
    if row is None:
        raise HTTPException(404, f"attempt {attempt_id} not found")
    item = _item(conn, user, row["item_id"])
    spec = AssignmentSpec.model_validate_json(item["answer_key"]) if item["kind"] == "assignment" else None
    return _attempt_view(conn, user, row, spec, spec is not None and _solution_open(conn, user, item["id"]))


@router.post("/api/items/{item_id}/hints")
async def next_hint(item_id: int, conn: Conn, user: User) -> dict[str, Any]:
    return store.reveal(conn, user, item_id, "hint")


@router.post("/api/items/{item_id}/solution")
async def show_solution(item_id: int, conn: Conn, user: User) -> dict[str, Any]:
    store.reveal(conn, user, item_id, "solution")
    spec = AssignmentSpec.model_validate_json(_item(conn, user, item_id)["answer_key"])
    return {"reference_solution": assignments.learner_solution(spec)}


# ---------------------------------------------------------------- helpers


def _item(conn: sqlite3.Connection, user: int, item_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT i.*, ps.lesson_id FROM practice_items i JOIN practice_sets ps ON ps.id = i.set_id"
        " JOIN nodes n ON n.id = ps.node_id AND n.user_id = ? WHERE i.id = ?", (user, item_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"item {item_id} not found")
    return row


def _set_result(conn: sqlite3.Connection, user: int, set_id: str) -> dict | None:
    r = conn.execute("SELECT passed, detail FROM set_results WHERE user_id = ? AND set_id = ?",
                     (user, set_id)).fetchone()
    return None if r is None else {"passed": bool(r["passed"]), **json.loads(r["detail"])}


def _solution_open(conn: sqlite3.Connection, user: int, item_id: int) -> bool:
    """Whether the reference solution (and expected values) may be shown: after a pass or a solution reveal."""
    return conn.execute(
        "SELECT 1 FROM attempts WHERE item_id = :i AND user_id = :u AND passed = 1"
        " UNION ALL SELECT 1 FROM reveals WHERE item_id = :i AND user_id = :u AND what = 'solution'",
        {"i": item_id, "u": user},
    ).fetchone() is not None


def _numbers(spec: AssignmentSpec, items: list[GradedItem], show_expected: bool) -> list[dict]:
    expected = assignments.expected_values(spec)
    return [{"id": i.id, "ok": i.verdict == "met", **({"expected": expected[i.id]} if show_expected else {})}
            for i in items if i.kind == "numeric"]


def _attempt_view(conn: sqlite3.Connection, user: int, row: sqlite3.Row, spec: AssignmentSpec | None,
                  show_expected: bool) -> dict:
    """The attempt; `files` are its uploads as POST /api/uploads described them, so a reopened task can resubmit."""
    answer = json.loads(row["answer"])
    ids = answer.get("uploads", [])
    uploads = {r["id"]: r for r in conn.execute(
        f"SELECT id, kind, name, bytes FROM uploads WHERE user_id = ? AND id IN ({','.join('?' * len(ids))})",
        (user, *ids))}
    view = {k: row[k] for k in ("id", "item_id", "status", "score", "error", "created_at", "graded_at")}
    view |= {"passed": None if row["passed"] is None else bool(row["passed"]), "answer": answer,
             "meta": json.loads(row["meta"]),
             "files": [upload_view(u, uploads[u]["kind"], uploads[u]["name"], uploads[u]["bytes"],
                                   json.loads((config.UPLOADS_DIR / u / "ingest.json").read_text())["warnings"])
                       for u in ids]}
    grade = None if row["grade"] is None else json.loads(row["grade"])
    if spec is not None and grade is not None:
        items = [GradedItem(**i) for i in grade["items"]]
        grade = {k: grade[k] for k in ("score", "passed", "feedback", "next_step", "submission_notes",
                                       "addressed_to_grader", "model_called")}
        grade["numbers"] = _numbers(spec, items, show_expected)
    return view | {"grade": grade}


def _item_view(conn: sqlite3.Connection, user: int, item: sqlite3.Row) -> dict:
    attempts = conn.execute("SELECT * FROM attempts WHERE item_id = ? AND user_id = ? ORDER BY id",
                            (item["id"], user)).fetchall()
    spec, hints, reveal = None, [], None
    if item["kind"] == "assignment":
        spec = AssignmentSpec.model_validate_json(item["answer_key"])
        hints = [spec.hints[r["n"]] for r in conn.execute(
            "SELECT n FROM reveals WHERE item_id = ? AND user_id = ? AND what = 'hint' ORDER BY n", (item["id"], user))]
        if _solution_open(conn, user, item["id"]):
            reveal = {"reference_solution": assignments.learner_solution(spec)}
    elif any(a["status"] == "graded" for a in attempts):
        key = json.loads(item["answer_key"])
        reveal = ({"reference_answer": key["reference_answer"]} if item["kind"] == "written"
                  else {"correct_choice": key["correct_choice"], "feedback": key["feedback"]})
    show_expected = reveal is not None
    return {"id": item["id"], "local_id": item["local_id"], "kind": item["kind"], "prompt": json.loads(item["prompt"]),
            "attempts": [_attempt_view(conn, user, a, spec, show_expected) for a in attempts], "hints_shown": hints,
            "reveal": reveal}


def _files(conn: sqlite3.Connection, user: int, spec: AssignmentSpec, upload_ids: list[str]) -> list[dict]:
    """The uploads as the grader sees them (f1.. in the order given), after checking they fit the task."""
    if len(upload_ids) > MAX_FILES:
        raise HTTPException(422, f"At most {MAX_FILES} files per answer.")
    if len(set(upload_ids)) != len(upload_ids):
        raise HTTPException(422, "The same file is attached twice.")
    rows = {r["id"]: r for r in conn.execute(
        f"SELECT * FROM uploads WHERE user_id = ? AND id IN ({','.join('?' * len(upload_ids))})", (user, *upload_ids))}
    if len(rows) != len(upload_ids):
        raise HTTPException(422, "An attached file was not found; upload it again.")
    allowed = {k for slot in spec.uploads for k in slot.kinds}
    refused = [rows[u]["name"] for u in upload_ids if rows[u]["kind"] not in allowed]
    if refused:
        takes = ", ".join(sorted(allowed)) or "no files"
        raise HTTPException(422, f"This task takes {takes}; it cannot use {', '.join(refused)}.")
    files = []
    for n, upload_id in enumerate(upload_ids, 1):
        record = json.loads((config.UPLOADS_DIR / upload_id / "ingest.json").read_text())
        files.append({"file_id": f"f{n}", "display_name": rows[upload_id]["name"], "kind": record["kind"],
                      "media_type": record["media_type"], "file": f"{upload_id}/{record['file']}",
                      "text_file": record.get("text_file") and f"{upload_id}/{record['text_file']}",
                      "text_chars": record.get("text_chars", 0)})
    return files


def _failure(exc: Exception) -> str:
    if isinstance(exc, LLMError) and exc.kind == "refusal":
        return "The grader declined to grade this answer (a model safeguard). Try again."
    return f"Grading failed ({type(exc).__name__}: {str(exc)[:300]}). Try again."


async def _grade_written(conn: sqlite3.Connection, user: int, item: sqlite3.Row, text: str, via: str) -> dict:
    if not text:
        raise HTTPException(422, "Write an answer first.")
    from edu.grading import grade

    attempt_id = store.start_attempt(conn, user, item["id"], {"text": text}, {"via": via})
    try:
        result = await grade(FinalQuestion.model_validate_json(item["answer_key"]), text, lesson_id=item["lesson_id"])
    except Exception as exc:
        log.exception("grading written attempt %s failed", attempt_id)
        store.finish_attempt(conn, user, attempt_id, error=_failure(exc))
        raise HTTPException(502, _failure(exc)) from exc
    first = store.finish_attempt(conn, user, attempt_id, score=result.score, passed=result.passed,
                                 grade=result.model_dump())
    set_result = (store.decide_basics_gate(conn, user, item["set_id"]) if item["local_id"] == "final"
                  else _set_result(conn, user, item["set_id"]))
    return {"id": attempt_id, "status": "graded", "score": result.score, "passed": result.passed,
            "grade": result.model_dump(), "first": first, "set_result": set_result}


async def _grade_assignment(bus: EventBus, user: int, attempt_id: int, item: sqlite3.Row, spec: AssignmentSpec,
                            answer: AnswerIn, files: list[dict]) -> None:
    event = {"type": "attempt", "attempt_id": attempt_id, "item_id": item["id"], "set_id": item["set_id"]}
    try:
        result, output = await assignments.grade(spec, text=answer.text, numbers=answer.numbers, files=files,
                                                 files_dir=config.UPLOADS_DIR)
    except Exception as exc:
        log.exception("grading assignment attempt %s failed", attempt_id)
        with closing(db.connect()) as conn:
            store.finish_attempt(conn, user, attempt_id, error=_failure(exc))
        bus.publish({**event, "status": "failed", "score": None, "passed": None, "set_result": None})
        return
    if result.addressed_to_grader:
        log.warning("assignment attempt %s addresses the grader (possible injection); flagged to the learner",
                    attempt_id)
    with closing(db.connect()) as conn:
        store.finish_attempt(conn, user, attempt_id, score=result.score, passed=result.passed,
                             grade={**result.model_dump(), "raw": None if output is None else output.model_dump()})
        set_result = store.decide_assignment_gate(conn, user, attempt_id)
    bus.publish({**event, "status": "graded", "score": result.score, "passed": result.passed, "set_result": set_result})
