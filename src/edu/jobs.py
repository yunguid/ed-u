"""In-process asyncio jobs and the single event bus behind GET /api/events.

- Slots (SLOTS): lesson 2 (a lesson spends minutes in one-call-at-a-time plan and critique stages, so a
  second one fills the background LLM slots meanwhile), structure 1 (topic placements and expands, serialized), links 1 (a placement's
  cross-link pass: it creates no nodes, so it does not wait behind a later placement's locate and generate),
  practice 1 (Apply/Project generation). A job waits for its slot; `start(kind, slot, work)` returns the job id at
  once.
- Every job transition publishes {"type": "job", "job_id", "kind": "lesson|placement|practice", "status",
  "message", "node_id", "lesson_id", "placement_id", "result"}: "start" (message "queued"), "progress"
  ("running"), then "done" ("done") or "error" (message "<ExceptionType>: <message>", or "cancelled").
- `cancel(job_id)` cancels the job's task; a `claude -p` call it is awaiting is killed with its process group
  (edu.llm). The job ends with an error event whose message is "cancelled". Cancelling a lesson job, queued or
  running, marks its lesson failed with error "cancelled" (resumable, like any failed lesson). Shutdown cancels
  tasks without this, so a lesson in flight then is failed as interrupted on the next start.
- A lesson job's result is {"lesson_id", "set_ids"}: on success it imports the Apply task the pipeline wrote
  (assignment.apply.json, a concept lesson's advanced set), then the lesson's basics set, which marks the lesson
  ready (edu.store.import_lesson_set). set_ids lists the basics set first.
- Events passed to the pipeline's emit() are published with "type": "lesson" and "lesson_id" filled in, and
  their "stage" is mirrored into the lessons row, except `assignment`: the Apply task is written alongside tts
  and scenes, so the row keeps the stage the lesson itself is at. emit() may be called from any thread.
- The bus stamps every event with "ts", the epoch seconds (float) at which it was published.
- Event ids increase monotonically, starting at the process start time in microseconds so they keep increasing
  across restarts. The last REPLAY_EVENTS events are kept for Last-Event-ID replay.
- Only one process runs jobs per data dir (flock on data/jobs.lock). On start it marks work left in flight by a
  previous process as failed (edu.store.fail_interrupted), so it can be retried or resumed.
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

from edu import assignments, config, db, store

log = logging.getLogger(__name__)

SLOTS = {"lesson": 2, "structure": 1, "links": 1, "practice": 1}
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
    kind: Literal["lesson", "placement", "practice"]
    since: int
    node_id: int | None = None
    lesson_id: str | None = None
    placement_id: int | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: Literal["start", "progress", "done", "error"] = "start"
    message: str = "queued"
    result: dict | None = None
    task: asyncio.Task | None = field(default=None, repr=False)


class JobManager:
    """Use as `async with JobManager() as jobs:` inside the event loop that should run the jobs."""

    def __init__(self) -> None:
        self.bus = EventBus()
        self.jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task] = set()
        self._slots = {name: asyncio.Semaphore(n) for name, n in SLOTS.items()}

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
            failed = store.fail_interrupted(conn)
        for lesson_id in failed["lessons"]:
            log.error("lesson %s was interrupted before it finished; marked failed so it can be resumed", lesson_id)
        for placement_id in failed["placements"]:
            log.error("placement %s was interrupted before it finished; marked failed", placement_id)
        for attempt_id in failed["attempts"]:
            log.error("attempt %s was interrupted while being graded; marked failed", attempt_id)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._lock_file.close()

    def start(
        self,
        kind: Literal["lesson", "placement", "practice"],
        slot: Literal["lesson", "structure", "links", "practice"],
        work: Callable[[], Awaitable[dict]],
        *,
        node_id: int | None = None,
        lesson_id: str | None = None,
        placement_id: int | None = None,
    ) -> str:
        """Run `work` in `slot` as a job; its return value is the job's result. Returns the job id."""
        job = Job(kind=kind, since=self.bus.last_id, node_id=node_id, lesson_id=lesson_id, placement_id=placement_id)
        self.jobs[job.id] = job
        self._publish(job)
        job.task = asyncio.create_task(self._run(job, self._slots[slot], work), name=f"{kind}-{job.id}")
        self._tasks.add(job.task)
        job.task.add_done_callback(self._tasks.discard)
        job.task.add_done_callback(lambda _: self._end_if_cancelled_unstarted(job))
        return job.id

    def _end_if_cancelled_unstarted(self, job: Job) -> None:
        """A task cancelled before its first step never enters _run, so publish its end here."""
        if job.status in LIVE:
            log.info("%s job %s was cancelled before it started", job.kind, job.id)
            job.status, job.message = "error", "cancelled"
            self._publish(job)

    def cancel(self, job_id: str) -> bool:
        """Cancel a queued or running job; False when it had already ended. A lesson job's lesson becomes failed
        ("cancelled") at once, before the job's error event, so it can be resumed or its node deleted."""
        job = self.jobs[job_id]
        if job.status not in LIVE:
            return False
        job.task.cancel()
        if job.kind == "lesson":
            with contextlib.closing(db.connect()) as conn:
                store.set_lesson_status(conn, job.lesson_id, "failed", "cancelled")
        return True

    def start_lesson(self, user_id: int, node_id: int) -> tuple[str, str | None]:
        """Start, join, resume or retake the node's latest lesson; returns (lesson_id, job_id).

        job_id is None for a ready lesson, unless its basics gate was decided without passing: then a new lesson
        (fresh plan and questions) starts, because only first attempts count. A lesson being generated returns
        its job; a failed one, or one left queued/running without a job, resumes under its id.
        """
        with contextlib.closing(db.connect()) as conn:
            lesson = store.latest_lesson(conn, user_id, node_id)
            if lesson is None or (lesson["status"] == "ready" and lesson["gate_failed"]):
                lesson_id = uuid.uuid4().hex[:12]
                lesson_dir = config.LESSONS_DIR / lesson_id
                lesson_dir.mkdir(parents=True)
                context = store.lesson_context(conn, user_id, node_id)
                (lesson_dir / "context.json").write_text(json.dumps(context, indent=2))
                store.create_lesson(conn, user_id, lesson_id, node_id)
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
                store.set_lesson_status(conn, lesson_id, "queued")

        async def work() -> dict:
            stage = None

            def on_event(event: dict) -> None:
                nonlocal stage
                event = {"type": "lesson", "lesson_id": lesson_id, **event}
                if event.get("stage") not in (None, stage, "assignment"):
                    stage = event["stage"]
                    with contextlib.closing(db.connect()) as conn:
                        store.set_lesson_stage(conn, lesson_id, stage)
                self.bus.publish(event)

            def emit(event: dict) -> None:
                if threading.get_ident() == self._loop_thread:
                    on_event(event)
                else:
                    self._loop.call_soon_threadsafe(on_event, event)

            lesson_dir = config.LESSONS_DIR / lesson_id
            with contextlib.closing(db.connect()) as conn:
                store.set_lesson_status(conn, lesson_id, "running")
                try:
                    from edu.pipeline import generate_lesson

                    await generate_lesson(lesson_id, emit)
                    if not (lesson_dir / "manifest.json").is_file():
                        raise RuntimeError("the pipeline finished without writing manifest.json")
                    apply_ids = []
                    if (lesson_dir / "assignment.apply.json").is_file():
                        spec = assignments.AssignmentSpec.model_validate_json(
                            (lesson_dir / "assignment.apply.json").read_text())
                        apply_ids.append(store.import_assignment_set(
                            conn, user_id, node_id, uuid.uuid4().hex[:12], "advanced", spec.model_dump(),
                            assignments.learner_view(spec)))
                    set_id = store.import_lesson_set(
                        conn,
                        user_id,
                        lesson_id,
                        uuid.uuid4().hex[:12],
                        json.loads((lesson_dir / "manifest.json").read_text()),
                        json.loads((lesson_dir / "answer_key.json").read_text()),
                        json.loads((lesson_dir / "plan.json").read_text())["final_question"],
                    )
                except Exception as exc:
                    store.set_lesson_status(conn, lesson_id, "failed", _describe(exc))
                    raise
            return {"lesson_id": lesson_id, "set_ids": [set_id, *apply_ids]}

        return lesson_id, self.start("lesson", "lesson", work, node_id=node_id, lesson_id=lesson_id)

    async def follow(self, job_id: str) -> AsyncIterator[dict]:
        """Yield a job's events (its job events plus its lesson's events) from the start, ending with done/error."""
        job = self.jobs[job_id]
        async with contextlib.aclosing(self.bus.subscribe(job.since)) as events:
            async for _, event in events:
                if event.get("job_id") == job.id or (event["type"] == "lesson" and event["lesson_id"] == job.lesson_id):
                    yield event
                    if event.get("job_id") == job.id and event["status"] not in LIVE:
                        return

    async def _run(self, job: Job, slot: asyncio.Semaphore, work: Callable[[], Awaitable[dict]]) -> None:
        try:
            async with slot:
                job.status, job.message = "progress", "running"
                self._publish(job)
                job.result = await work()
        except asyncio.CancelledError:
            log.info("%s job %s was cancelled", job.kind, job.id)
            job.status, job.message = "error", "cancelled"
            self._publish(job)
            raise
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
                "placement_id": job.placement_id,
                "result": job.result,
            }
        )


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
