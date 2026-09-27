"""In-process asyncio jobs and the single event bus behind GET /api/events.

- Lesson jobs run one at a time; curriculum jobs up to CURRICULUM_CONCURRENCY at once.
- Every job transition publishes {"type": "job", "job_id", "kind": "lesson|curriculum", "status", "message",
  "node_id", "lesson_id", "result"} in the lesson events' status vocabulary: "start" (message "queued"), "progress"
  ("running"), then "done" ("done") or "error" (message "<ExceptionType>: <message>"). A curriculum job's result
  is graph.apply_proposal's return value; a lesson job's is {"lesson_id"}.
- Events passed to the pipeline's emit() are published with "type": "lesson" and "lesson_id" filled in, and
  their "stage" is mirrored into the lessons row. emit() may be called from any thread.
- The bus stamps every event with "ts", the epoch seconds (float) at which it was published.
- Event ids increase monotonically, starting at the process start time in microseconds so they keep increasing
  across restarts. The last REPLAY_EVENTS events are kept for Last-Event-ID replay.
- Only one process runs jobs per data dir (flock on data/jobs.lock). On start it marks lessons left
  queued/running by a previous process as failed, so they can be resumed.
"""

import asyncio
import contextlib
import fcntl
import json
import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from edu import config, db, graph

log = logging.getLogger(__name__)

CURRICULUM_CONCURRENCY = 2
REPLAY_EVENTS = 2000
LIVE = ("start", "progress")


class JobsLocked(RuntimeError):
    pass


class EventBus:
    def __init__(self) -> None:
        self._next_id = time.time_ns() // 1000
        self._buffer: deque[tuple[int, dict]] = deque(maxlen=REPLAY_EVENTS)
        self._subscribers: set[asyncio.Queue[tuple[int, dict]]] = set()

    @property
    def last_id(self) -> int:
        return self._next_id - 1

    def publish(self, event: dict) -> int:
        """Stamp a copy of `event` with "ts" (epoch seconds) and send it to every subscriber; returns its id."""
        event = {**event, "ts": time.time()}
        event_id = self._next_id
        self._next_id += 1
        self._buffer.append((event_id, event))
        for queue in self._subscribers:
            queue.put_nowait((event_id, event))
        return event_id

    async def subscribe(self, after: int | None = None) -> AsyncIterator[tuple[int, dict]]:
        """Yield (id, event) forever: buffered events with id > after (none if after is None), then live ones."""
        queue: asyncio.Queue[tuple[int, dict]] = asyncio.Queue()
        backlog = [item for item in self._buffer if after is not None and item[0] > after]
        self._subscribers.add(queue)
        try:
            for item in backlog:
                yield item
            while True:
                yield await queue.get()
        finally:
            self._subscribers.discard(queue)


@dataclass
class Job:
    kind: Literal["lesson", "curriculum"]
    since: int
    node_id: int | None = None
    lesson_id: str | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: Literal["start", "progress", "done", "error"] = "start"
    message: str = "queued"
    result: dict | None = None


class JobManager:
    """Use as `async with JobManager() as jobs:` inside the event loop that should run the jobs."""

    def __init__(self) -> None:
        self.bus = EventBus()
        self.jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task] = set()
        self._lesson_slot = asyncio.Semaphore(1)
        self._curriculum_slots = asyncio.Semaphore(CURRICULUM_CONCURRENCY)

    async def __aenter__(self) -> "JobManager":
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._lock_file = open(config.DATA_DIR / "jobs.lock", "w")
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._lock_file.close()
            raise JobsLocked(f"another edu process is already running jobs on {config.DATA_DIR}") from None
        self._loop = asyncio.get_running_loop()
        self._loop_thread = threading.get_ident()
        with contextlib.closing(db.connect()) as conn:
            for lesson_id in graph.fail_interrupted_lessons(conn):
                log.error("lesson %s was interrupted before it finished; marked failed so it can be resumed", lesson_id)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._lock_file.close()

    def start_curriculum(
        self, *, focus_text: str | None, node_id: int | None, direction: Literal["topic", "prereqs", "deeper"]
    ) -> str:
        if node_id is not None:
            with contextlib.closing(db.connect()) as conn:
                graph.get_node(conn, node_id)
        job = Job(kind="curriculum", since=self.bus.last_id, node_id=node_id)

        async def work() -> dict:
            from edu.curriculum import propose

            with contextlib.closing(db.connect()) as conn:
                snapshot = graph.snapshot(conn)
            proposal = await propose(
                focus_text=focus_text, node_id=node_id, direction=direction, graph_snapshot=snapshot
            )
            with contextlib.closing(db.connect()) as conn:
                result = graph.apply_proposal(conn, proposal)
            if result["rejected"]:
                log.warning("curriculum job %s skipped parts of the proposal: %s", job.id, result["rejected"])
            return result

        self._spawn(job, self._curriculum_slots, work)
        return job.id

    def start_lesson(self, node_id: int) -> tuple[str, str | None]:
        """Start, join, resume or retake the node's latest lesson; returns (lesson_id, job_id).

        job_id is None for a ready lesson, unless its final answer was graded without passing the lesson gate: then
        a new lesson (fresh plan and questions) starts, because only first checkpoint attempts count. A lesson being
        generated returns its job; a failed one, or one left queued/running without a job, resumes under its id.
        """
        with contextlib.closing(db.connect()) as conn:
            graph.get_node(conn, node_id)
            lesson = graph.latest_lesson(conn, node_id)
            if lesson is None or (lesson["status"] == "ready" and graph.gate_failed(conn, lesson["id"])):
                lesson_id = uuid.uuid4().hex[:12]
                lesson_dir = config.LESSONS_DIR / lesson_id
                lesson_dir.mkdir(parents=True)
                context = graph.lesson_context(conn, node_id)
                (lesson_dir / "context.json").write_text(json.dumps(context, indent=2))
                graph.create_lesson(conn, lesson_id, node_id)
            elif lesson["status"] == "ready":
                return lesson["id"], None
            else:
                lesson_id = lesson["id"]
                active = next((j for j in self.jobs.values() if j.lesson_id == lesson_id and j.status in LIVE), None)
                if active is not None:
                    return lesson_id, active.id
                if lesson["status"] != "failed":
                    log.error(
                        "lesson %s is %s without a job (a status write failed); resuming it", lesson_id, lesson["status"]
                    )
                graph.set_lesson_status(conn, lesson_id, "queued")
        job = Job(kind="lesson", since=self.bus.last_id, node_id=node_id, lesson_id=lesson_id)

        async def work() -> dict:
            stage = None

            def on_event(event: dict) -> None:
                nonlocal stage
                event = {"type": "lesson", "lesson_id": lesson_id, **event}
                if event.get("stage") and event["stage"] != stage:
                    stage = event["stage"]
                    with contextlib.closing(db.connect()) as conn:
                        graph.set_lesson_stage(conn, lesson_id, stage)
                self.bus.publish(event)

            def emit(event: dict) -> None:
                if threading.get_ident() == self._loop_thread:
                    on_event(event)
                else:
                    self._loop.call_soon_threadsafe(on_event, event)

            with contextlib.closing(db.connect()) as conn:
                graph.set_lesson_status(conn, lesson_id, "running")
                try:
                    from edu.pipeline import generate_lesson

                    await generate_lesson(lesson_id, emit)
                    if not (config.LESSONS_DIR / lesson_id / "manifest.json").is_file():
                        raise RuntimeError("the pipeline finished without writing manifest.json")
                except Exception as exc:
                    graph.set_lesson_status(conn, lesson_id, "failed", _describe(exc))
                    raise
                graph.set_lesson_status(conn, lesson_id, "ready")
            return {"lesson_id": lesson_id}

        self._spawn(job, self._lesson_slot, work)
        return lesson_id, job.id

    async def follow(self, job_id: str) -> AsyncIterator[dict]:
        """Yield a job's events (its job events plus its lesson's events) from the start, ending with done/error."""
        job = self.jobs[job_id]
        async with contextlib.aclosing(self.bus.subscribe(job.since)) as events:
            async for _, event in events:
                if event.get("job_id") == job.id or (event["type"] == "lesson" and event["lesson_id"] == job.lesson_id):
                    yield event
                    if event.get("job_id") == job.id and event["status"] not in LIVE:
                        return

    def _spawn(self, job: Job, slot: asyncio.Semaphore, work: Callable[[], Awaitable[dict]]) -> None:
        self.jobs[job.id] = job
        self._publish(job)
        task = asyncio.create_task(self._run(job, slot, work), name=f"{job.kind}-{job.id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, job: Job, slot: asyncio.Semaphore, work: Callable[[], Awaitable[dict]]) -> None:
        async with slot:
            job.status, job.message = "progress", "running"
            self._publish(job)
            try:
                job.result = await work()
            except Exception as exc:
                log.exception("%s job %s failed", job.kind, job.id)
                job.status, job.message = "error", _describe(exc)
            else:
                job.status, job.message = "done", "done"
            self._publish(job)

    def _publish(self, job: Job) -> None:
        self.bus.publish(
            {
                "type": "job",
                "job_id": job.id,
                "kind": job.kind,
                "status": job.status,
                "message": job.message,
                "node_id": job.node_id,
                "lesson_id": job.lesson_id,
                "result": job.result,
            }
        )


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
