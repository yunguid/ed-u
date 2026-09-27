"""Voice tutor routes.

- POST /api/transcriptions?lesson_id= takes a raw browser recording (any Content-Type ffmpeg reads) of at most
  5 MB (413 above) and returns {text, speech, voiced_s, audio_s, stt_s}. A recording without speech is not
  transcribed (speech false, text ""); an unreadable one is 422. With a lesson_id, Whisper gets the lesson's
  vocabulary prompt. The audio is deleted before the response.
- POST /api/lessons/{id}/ask {t, question, via} answers a question about a ready lesson (409 otherwise) as a
  text/event-stream of `data: <json>` events: {type:"delta",text}..., then {type:"done",qa_id,see_beat,see_time}
  (the exchange is stored in tutor_qa) or {type:"error",message} (nothing stored, logged at ERROR).
- GET /api/lessons/{id}/questions returns this lesson's tutor_qa rows, oldest first, each with see_time (the
  start of see_beat in the video, or null). The Theater calls it when a lesson opens, so it also starts loading
  the speech-to-text model in the background.
"""

import json
import logging
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import aclosing, closing
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from edu import config, db, llm, store, stt, tutor
from edu.api import Conn, Text, User

log = logging.getLogger(__name__)

router = APIRouter()

MAX_AUDIO_BYTES = 5 * 1024 * 1024


class AskIn(BaseModel):
    t: float = Field(ge=0)
    question: Text
    via: Literal["voice", "typed"] = "typed"


@router.post("/api/transcriptions")
async def transcribe(request: Request, conn: Conn, user: User, lesson_id: str | None = None) -> dict[str, Any]:
    prompt = None
    if lesson_id is not None:
        _ready_lesson(conn, user, lesson_id)
        prompt = stt.lesson_prompt(json.loads((config.LESSONS_DIR / lesson_id / "plan.json").read_text()))
    declared = request.headers.get("content-length")
    if declared is not None and int(declared) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "the recording is over 5 MB")
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "the recording is over 5 MB")
    if not audio:
        raise HTTPException(422, "the recording is empty")
    try:
        result = await stt.transcribe_recording(bytes(audio), prompt)
    except stt.DecodeError as e:
        log.error("could not decode a %d-byte %s recording: %s", len(audio), request.headers.get("content-type"), e)
        raise HTTPException(422, f"could not read the recording: {e}") from None
    log.info("transcription: %d bytes, %.2f s audio, speech=%s, voiced %.2f s, stt %.3f s", len(audio),
             result.audio_s, result.speech, result.voiced_s, result.stt_s)
    return asdict(result)


@router.post("/api/lessons/{lesson_id}/ask")
async def ask(lesson_id: str, body: AskIn, conn: Conn, user: User) -> StreamingResponse:
    asked = time.monotonic()
    _ready_lesson(conn, user, lesson_id)
    lesson = tutor.Lesson.load(config.LESSONS_DIR / lesson_id)
    history = store.list_tutor_qa(conn, user, lesson_id)
    events = _answer_events(user, lesson, body, history, _answered(conn, user, lesson_id), asked)
    return StreamingResponse(events, media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@router.get("/api/lessons/{lesson_id}/questions")
async def questions(lesson_id: str, conn: Conn, user: User) -> list[dict[str, Any]]:
    rows = store.list_tutor_qa(conn, user, lesson_id)
    stt.warm()
    if not rows:
        return []
    lesson = tutor.Lesson.load(config.LESSONS_DIR / lesson_id)
    return [row | {"see_time": _start(lesson, row["see_beat"])} for row in rows]


async def _answer_events(user: int, lesson: tutor.Lesson, body: AskIn, history: list[dict], answered: set[str],
                         asked: float) -> AsyncIterator[str]:
    reply = tutor.Reply(lesson)
    first_text_s = None
    try:
        parts = tutor.stream_answer(lesson, body.t, body.question, body.via, history, answered, reply)
        async with aclosing(parts):
            async for text in parts:
                if first_text_s is None:
                    first_text_s = time.monotonic() - asked
                yield _event({"type": "delta", "text": text})
        if not reply.text:
            raise ValueError("the model returned no answer text")
    except llm.LLMError as e:
        log.error("tutor question on lesson %s failed: %s", lesson.id, e)
        message = ("The tutor declined to answer that. Rephrase it and try again." if e.kind == "refusal"
                   else "The tutor could not answer. Try again.")
        yield _event({"type": "error", "message": message})
        return
    except Exception:
        log.exception("tutor question on lesson %s failed", lesson.id)
        yield _event({"type": "error", "message": "The tutor could not answer. Try again."})
        return
    with closing(db.connect()) as conn:
        qa_id = store.add_tutor_qa(conn, user, lesson.id, body.t, body.question, body.via, reply.text, reply.see_beat)
    log.info("tutor answer on lesson %s: first text %.2f s, done %.2f s after the request", lesson.id, first_text_s,
             time.monotonic() - asked)
    yield _event({"type": "done", "qa_id": qa_id, "see_beat": reply.see_beat,
                  "see_time": _start(lesson, reply.see_beat)})


def _event(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


def _start(lesson: tutor.Lesson, beat_id: str | None) -> float | None:
    beat = lesson.beat(beat_id)
    return None if beat is None else round(beat.start, 3)


def _ready_lesson(conn: sqlite3.Connection, user: int, lesson_id: str) -> None:
    status = store.get_lesson(conn, user, lesson_id)["status"]
    if status != "ready":
        raise HTTPException(409, f"lesson {lesson_id} is {status}, not ready")


def _answered(conn: sqlite3.Connection, user: int, lesson_id: str) -> set[str]:
    """Local ids of the lesson's basics items (c1.., 'final') this user has a graded answer for."""
    return {r[0] for r in conn.execute(
        "SELECT DISTINCT i.local_id FROM practice_items i JOIN practice_sets ps ON ps.id = i.set_id"
        " JOIN attempts a ON a.item_id = i.id AND a.user_id = ? AND a.status = 'graded' WHERE ps.lesson_id = ?",
        (user, lesson_id))}
