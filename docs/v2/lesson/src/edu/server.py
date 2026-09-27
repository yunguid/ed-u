"""FastAPI app: the HTTP API, the SSE event stream, lesson media, and the built web UI (web/dist).

Contracts other modules rely on:

1. POST /api/nodes/{id}/lesson writes data/lessons/<id>/context.json (id = 12 hex chars; shape documented in
   edu.graph), then creates the lessons row, before awaiting edu.pipeline.generate_lesson(lesson_id, emit).
   The node's latest lesson moves queued -> running (stage taken from emit events) -> ready | failed
   (error = "<ExceptionType>: <message>"). It becomes ready only if generate_lesson returned and manifest.json
   exists. POSTing again returns a queued/running lesson with its job, resumes a failed lesson under the same id
   (the pipeline is idempotent), and returns a ready lesson with job_id null, unless that lesson's final answer
   was graded without passing the gate: then it starts a new lesson, a retake with fresh questions.
2. The pipeline writes data/lessons/<id>/answer_key.json = {"<checkpoint_id>": {"kind": "prediction|check",
   "correct_choice": int, "feedback": [str, str, str]}} (edu.schemas.AnswerKeyEntry). The choice index and the
   feedback list follow the order in which manifest.json SHOWS the options.
3. POST /api/lessons/{id}/checkpoints/{cid} {choice, rewatched} grades against answer_key.json, records only
   the first attempt as the event checkpoint_answered {cid, kind, correct, rewatched}, and returns
   {correct, correct_choice, feedback, first_attempt}.
4. POST /api/lessons/{id}/final {answer} validates plan.json's final_question, awaits
   edu.grading.grade(final_question, answer, lesson_id=...) -> GradeResult and returns {score, passed,
   verdicts, feedback, reference_answer, gate: {mcq_accuracy, passed}, first_attempt}. Only the first graded
   answer counts: it records final_graded {score, passed}, plus lesson_passed {mcq_accuracy, score} when the
   lesson gate (edu.graph) passes. Later answers are graded as practice, record nothing, and report the gate
   the first answer decided, because the reference answer is revealed after the first grading.
   Both answer endpoints return 409 until the lesson is ready; a grading failure returns 502.
5. GET /api/events is one SSE stream of unnamed events (read them with EventSource.onmessage): `data` is the
   JSON event, whose "type" is "job" or "lesson" (shapes in edu.jobs), and `id` is the bus id. On reconnect the
   browser's Last-Event-ID header replays newer buffered events. Refetch /api/graph on every `open` event to
   cover anything the buffer no longer holds (e.g. after a server restart).
6. The Host header must be localhost or 127.0.0.1 (any port), else 400. An Origin header, when present, must
   equal http://<Host>, else 403. A dev proxy must therefore keep the browser's Host header (Vite's default;
   do not set changeOrigin).
7. /media/<path> serves .mp4, .vtt, .wav and .png files under data/ with Range support. Other files (answer
   keys, plans, the database) are never served.
"""

import json
import logging
import sqlite3
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints, TypeAdapter
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from edu import config, db, graph
from edu.jobs import JobManager
from edu.schemas import AnswerKeyEntry, FinalQuestion

log = logging.getLogger(__name__)

ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
MEDIA_SUFFIXES = {".mp4", ".vtt", ".wav", ".png"}
ANSWER_KEY = TypeAdapter(dict[str, AnswerKeyEntry])

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class TopicIn(BaseModel):
    text: Text


class NodeIn(BaseModel):
    title: Text
    summary: str = ""
    prereq_ids: list[int] = []


class ExpandIn(BaseModel):
    direction: Literal["prereqs", "deeper"]


class EdgeIn(BaseModel):
    src: int
    dst: int


class CheckpointIn(BaseModel):
    choice: int
    rewatched: bool = False


class FinalIn(BaseModel):
    answer: Text


async def get_conn() -> AsyncIterator[sqlite3.Connection]:
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


async def get_jobs(request: Request) -> JobManager:
    return request.app.state.jobs


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
Jobs = Annotated[JobManager, Depends(get_jobs)]

api = APIRouter(prefix="/api")


@api.get("/graph")
async def read_graph(conn: Conn) -> dict[str, Any]:
    return graph.snapshot(conn)


@api.post("/topics")
async def create_topic(body: TopicIn, jobs: Jobs) -> dict[str, str]:
    return {"job_id": jobs.start_curriculum(focus_text=body.text, node_id=None, direction="topic")}


@api.post("/nodes")
async def create_node(body: NodeIn, conn: Conn) -> dict[str, Any]:
    node_id = graph.add_node(conn, title=body.title, summary=body.summary, prereq_ids=body.prereq_ids)
    return graph.node_view(conn, node_id)


@api.post("/nodes/{node_id}/expand")
async def expand_node(node_id: int, body: ExpandIn, jobs: Jobs) -> dict[str, str]:
    return {"job_id": jobs.start_curriculum(focus_text=None, node_id=node_id, direction=body.direction)}


@api.delete("/nodes/{node_id}")
async def remove_node(node_id: int, conn: Conn) -> dict[str, bool]:
    graph.delete_node(conn, node_id)
    return {"ok": True}


@api.post("/edges")
async def create_edge(body: EdgeIn, conn: Conn) -> dict[str, bool]:
    graph.add_edge(conn, body.src, body.dst)
    return {"ok": True}


@api.delete("/edges")
async def remove_edge(body: EdgeIn, conn: Conn) -> dict[str, bool]:
    graph.delete_edge(conn, body.src, body.dst)
    return {"ok": True}


@api.post("/nodes/{node_id}/lesson")
async def start_lesson(node_id: int, jobs: Jobs) -> dict[str, str | None]:
    lesson_id, job_id = jobs.start_lesson(node_id)
    return {"lesson_id": lesson_id, "job_id": job_id}


@api.get("/lessons/{lesson_id}")
async def read_lesson(lesson_id: str, conn: Conn) -> dict[str, Any]:
    lesson = graph.get_lesson(conn, lesson_id)
    manifest = _read_json(lesson_id, "manifest.json") if lesson["status"] == "ready" else None
    return {"status": lesson["status"], "stage": lesson["stage"], "error": lesson["error"], "manifest": manifest}


@api.post("/lessons/{lesson_id}/checkpoints/{cid}")
async def answer_checkpoint(lesson_id: str, cid: str, body: CheckpointIn, conn: Conn) -> dict[str, Any]:
    lesson = _ready_lesson(conn, lesson_id)
    entry = _answer_key(lesson_id).get(cid)
    if entry is None:
        raise HTTPException(404, f"checkpoint {cid} not found in lesson {lesson_id}")
    if not 0 <= body.choice < len(entry.feedback):
        raise HTTPException(422, f"choice must be between 0 and {len(entry.feedback) - 1}")
    correct = body.choice == entry.correct_choice
    first_attempt = graph.record_event(
        conn,
        "checkpoint_answered",
        node_id=lesson["node_id"],
        lesson_id=lesson_id,
        payload={"cid": cid, "kind": entry.kind, "correct": correct, "rewatched": body.rewatched},
    )
    return {
        "correct": correct,
        "correct_choice": entry.correct_choice,
        "feedback": entry.feedback,
        "first_attempt": first_attempt,
    }


@api.post("/lessons/{lesson_id}/final")
async def answer_final(lesson_id: str, body: FinalIn, conn: Conn) -> dict[str, Any]:
    lesson = _ready_lesson(conn, lesson_id)
    final_question = FinalQuestion.model_validate(_read_json(lesson_id, "plan.json")["final_question"])
    from edu.grading import grade

    try:
        result = await grade(final_question, body.answer, lesson_id=lesson_id)
    except Exception as exc:
        log.exception("grading the final answer of lesson %s failed", lesson_id)
        raise HTTPException(502, f"grading failed: {type(exc).__name__}: {exc}") from exc
    check_ids = [cid for cid, entry in _answer_key(lesson_id).items() if entry.kind == "check"]
    mcq_accuracy = graph.check_accuracy(conn, lesson_id, check_ids)
    first_attempt = not graph.final_graded(conn, lesson_id)
    if first_attempt:
        graph.record_event(
            conn,
            "final_graded",
            node_id=lesson["node_id"],
            lesson_id=lesson_id,
            payload={"score": result.score, "passed": result.passed},
        )
        passed = graph.gate_passes(mcq_accuracy, result.passed)
        if passed:
            graph.record_event(
                conn,
                "lesson_passed",
                node_id=lesson["node_id"],
                lesson_id=lesson_id,
                payload={"mcq_accuracy": mcq_accuracy, "score": result.score},
            )
    else:
        passed = not graph.gate_failed(conn, lesson_id)
    return {
        **result.model_dump(),
        "reference_answer": final_question.reference_answer,
        "gate": {"mcq_accuracy": mcq_accuracy, "passed": passed},
        "first_attempt": first_attempt,
    }


@api.get("/events", response_class=EventSourceResponse)
async def stream_events(
    jobs: Jobs, last_event_id: Annotated[int | None, Header()] = None
) -> AsyncIterable[ServerSentEvent]:
    async for event_id, event in jobs.bus.subscribe(last_event_id):
        yield ServerSentEvent(data=event, id=str(event_id))


async def serve_media(path: str) -> FileResponse:
    root = config.DATA_DIR.resolve()
    file = (root / path).resolve()
    if file.suffix not in MEDIA_SUFFIXES or not file.is_relative_to(root) or not file.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(file)


async def serve_spa(path: str) -> FileResponse:
    if path == "api" or path.startswith("api/"):
        raise HTTPException(404, "not found")
    dist = config.WEB_DIST.resolve()
    file = (dist / path).resolve()
    if path and file.is_relative_to(dist) and file.is_file():
        return FileResponse(file)
    if not (dist / "index.html").is_file():
        raise HTTPException(404, "the web UI is not built; run `npm run build` in web/")
    return FileResponse(dist / "index.html")


class SameOriginMiddleware:
    """Refuse (403) any request whose Origin header is not the app's own origin, http://<Host>."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if origin is not None and origin != f"http://{headers.get('host')}":
                await JSONResponse({"detail": "cross-origin request refused"}, 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with JobManager() as jobs:
            app.state.jobs = jobs
            yield

    app = FastAPI(title="ed-u", lifespan=lifespan)
    app.add_middleware(SameOriginMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.add_exception_handler(graph.NotFound, _not_found)
    app.add_exception_handler(graph.Conflict, _conflict)
    app.include_router(api)
    app.add_api_route("/media/{path:path}", serve_media, methods=["GET"])
    app.add_api_route("/{path:path}", serve_spa, methods=["GET"], include_in_schema=False)
    return app


def _ready_lesson(conn: sqlite3.Connection, lesson_id: str) -> dict[str, Any]:
    lesson = graph.get_lesson(conn, lesson_id)
    if lesson["status"] != "ready":
        raise HTTPException(409, f"lesson {lesson_id} is {lesson['status']}, not ready")
    return lesson


def _read_json(lesson_id: str, name: str) -> Any:
    return json.loads((config.LESSONS_DIR / lesson_id / name).read_text())


def _answer_key(lesson_id: str) -> dict[str, AnswerKeyEntry]:
    return ANSWER_KEY.validate_json((config.LESSONS_DIR / lesson_id / "answer_key.json").read_bytes())


async def _not_found(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 404)


async def _conflict(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 409)
