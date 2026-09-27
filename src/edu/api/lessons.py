"""Lesson routes: start/resume/retake, lesson status and manifest, and the v1 checkpoint and final-answer flows,
which now write attempts on the lesson's basics set.

- POST /api/nodes/{id}/lesson: see JobManager.start_lesson. The lesson's kind and tier are set at creation.
- GET /api/lessons/active lists the lessons being generated (edu.store.list_active_lessons), for the queue.
- POST /api/lessons/{id}/checkpoints/{cid} {choice, rewatched} grades against the item's answer key (choice index
  and feedback in the order manifest.json SHOWS the options), records the attempt, and returns {correct,
  correct_choice, feedback, first_attempt}. Only first attempts count toward the gate.
- POST /api/lessons/{id}/final {answer, via} awaits edu.grading.grade(final_question, answer, lesson_id=...) and
  returns {score, passed, verdicts, feedback, reference_answer, gate: {mcq_accuracy, passed}, first_attempt}. The
  first graded answer decides the basics gate (edu.store.decide_basics_gate); later answers are graded as practice
  and report the recorded gate, because the reference answer is revealed after the first grading. A grading
  failure keeps the attempt as failed and returns 502.
- Both answer routes return 409 until the lesson is ready. GET /api/lessons/{id} returns 409 (ERROR log) for a
  ready lesson whose manifest.json is missing.
"""

import json
import logging
import sqlite3
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from edu import config, store
from edu.api import Conn, Jobs, Text, User
from edu.schemas import AnswerKeyEntry, FinalQuestion

log = logging.getLogger(__name__)

router = APIRouter()


class CheckpointIn(BaseModel):
    choice: int
    rewatched: bool = False


class FinalIn(BaseModel):
    answer: Text
    via: Literal["voice", "typed"] = "typed"


@router.post("/api/nodes/{node_id}/lesson")
async def start_lesson(node_id: int, jobs: Jobs, user: User) -> dict[str, str | None]:
    lesson_id, job_id = jobs.start_lesson(user, node_id)
    return {"lesson_id": lesson_id, "job_id": job_id}


@router.get("/api/lessons/active")
async def active_lessons(conn: Conn, user: User) -> list[dict[str, Any]]:
    return store.list_active_lessons(conn, user)


@router.get("/api/lessons/{lesson_id}")
async def read_lesson(lesson_id: str, conn: Conn, user: User) -> dict[str, Any]:
    lesson = store.get_lesson(conn, user, lesson_id)
    manifest = None
    if lesson["status"] == "ready":
        path = config.LESSONS_DIR / lesson_id / "manifest.json"
        if not path.is_file():
            log.error("lesson %s is ready but %s is missing", lesson_id, path)
            raise HTTPException(409, f"lesson {lesson_id} is ready but its files are missing, so it cannot play")
        manifest = json.loads(path.read_text())
    return {k: lesson[k] for k in ("status", "stage", "error", "kind", "tier", "set_id")} | {"manifest": manifest}


@router.post("/api/lessons/{lesson_id}/checkpoints/{cid}")
async def answer_checkpoint(lesson_id: str, cid: str, body: CheckpointIn, conn: Conn, user: User) -> dict[str, Any]:
    _ready_lesson(conn, user, lesson_id)
    item = store.lesson_item(conn, user, lesson_id, cid)
    if item["kind"] not in ("prediction", "mcq"):
        raise HTTPException(404, f"checkpoint {cid} not found in lesson {lesson_id}")
    entry = AnswerKeyEntry.model_validate_json(item["answer_key"])
    if not 0 <= body.choice < len(entry.feedback):
        raise HTTPException(422, f"choice must be between 0 and {len(entry.feedback) - 1}")
    correct = body.choice == entry.correct_choice
    _, first_attempt = store.record_graded_attempt(
        conn, user, item["id"], {"choice": body.choice}, float(correct), correct,
        {"correct_choice": entry.correct_choice, "feedback": entry.feedback}, {"rewatched": body.rewatched},
    )
    return {
        "correct": correct,
        "correct_choice": entry.correct_choice,
        "feedback": entry.feedback,
        "first_attempt": first_attempt,
    }


@router.post("/api/lessons/{lesson_id}/final")
async def answer_final(lesson_id: str, body: FinalIn, conn: Conn, user: User) -> dict[str, Any]:
    lesson = _ready_lesson(conn, user, lesson_id)
    item = store.lesson_item(conn, user, lesson_id, "final")
    final_question = FinalQuestion.model_validate_json(item["answer_key"])
    from edu.grading import grade

    attempt_id = store.start_attempt(conn, user, item["id"], {"text": body.answer}, {"via": body.via})
    try:
        result = await grade(final_question, body.answer, lesson_id=lesson_id)
    except Exception as exc:
        log.exception("grading the final answer of lesson %s failed", lesson_id)
        store.finish_attempt(conn, user, attempt_id, error=f"{type(exc).__name__}: {exc}")
        raise HTTPException(502, f"grading failed: {type(exc).__name__}: {exc}") from exc
    first_attempt = store.finish_attempt(
        conn, user, attempt_id, score=result.score, passed=result.passed, grade=result.model_dump()
    )
    gate = store.decide_basics_gate(conn, user, lesson["set_id"])
    return {
        **result.model_dump(),
        "reference_answer": final_question.reference_answer,
        "gate": {"mcq_accuracy": gate["mcq_accuracy"], "passed": gate["passed"]},
        "first_attempt": first_attempt,
    }


def _ready_lesson(conn: sqlite3.Connection, user: int, lesson_id: str) -> dict[str, Any]:
    lesson = store.get_lesson(conn, user, lesson_id)
    if lesson["status"] != "ready":
        raise HTTPException(409, f"lesson {lesson_id} is {lesson['status']}, not ready")
    return lesson
