import asyncio
import json
import logging
import os
import stat
import sys
import textwrap
import threading
import time

import pytest
from pydantic import BaseModel

from edu import config, db, llm, store
from edu.jobs import EventBus, JobManager, JobsLocked

U = db.LOCAL_USER


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


async def finish(jobs: JobManager, job_id: str) -> dict:
    async for event in jobs.follow(job_id):
        pass
    return event


def test_each_slot_runs_at_most_its_size_at_a_time_and_slots_run_side_by_side(conn, ai):
    ai.delay = 0.05
    nodes = [store.create_node(conn, U, f"Node {i}") for i in range(3)]
    running = {"structure": 0, "practice": 0, "both": 0}
    peak = dict(running)

    def work(slot):
        async def body() -> dict:
            for key in (slot, "both"):
                running[key] += 1
                peak[key] = max(peak[key], running[key])
            await asyncio.sleep(0.05)
            for key in (slot, "both"):
                running[key] -= 1
            return {"slot": slot}
        return body

    async def scenario():
        async with JobManager() as jobs:
            job_ids = [jobs.start_lesson(U, n)[1] for n in nodes]
            job_ids += [jobs.start("placement", "structure", work("structure"), placement_id=i) for i in range(3)]
            job_ids += [jobs.start("practice", "practice", work("practice"), node_id=nodes[0]) for _ in range(3)]
            return await asyncio.gather(*(finish(jobs, j) for j in job_ids))

    ends = run(scenario())
    assert [e["status"] for e in ends] == ["done"] * 9
    assert ai.peak == {"lesson": 2} and peak == {"structure": 1, "practice": 1, "both": 2}
    assert [(e["kind"], e["placement_id"], e["result"]) for e in ends[3:6]] == [
        ("placement", i, {"slot": "structure"}) for i in range(3)]


def test_a_finished_lesson_job_imports_the_basics_set_and_reports_it(conn, ai):
    node = store.create_node(conn, U, "Chain rule")

    async def scenario():
        async with JobManager() as jobs:
            lesson_id, job_id = jobs.start_lesson(U, node)
            return lesson_id, await finish(jobs, job_id)

    lesson_id, end = run(scenario())
    (set_id,) = end["result"]["set_ids"]
    assert end["result"] == {"lesson_id": lesson_id, "set_ids": [set_id]}
    lesson = store.get_lesson(conn, U, lesson_id)
    assert (lesson["status"], lesson["set_id"], lesson["kind"], lesson["tier"]) == ("ready", set_id, "concept", "basics")
    items = conn.execute("SELECT local_id, kind FROM practice_items WHERE set_id = ? ORDER BY ord", (set_id,)).fetchall()
    assert [tuple(i) for i in items] == [("p1", "prediction"), ("c1", "mcq"), ("c2", "mcq"), ("c3", "mcq"),
                                         ("c4", "mcq"), ("final", "written")]
    assert ai.contexts[lesson_id]["node"]["title"] == "Chain rule" and ai.contexts[lesson_id]["tier"] == "basics"


def test_events_emitted_from_a_worker_thread_are_published_on_the_loop_thread(conn, ai, monkeypatch):
    ai.emit_from_thread = True
    node = store.create_node(conn, U, "Threads")
    published = []
    publish = EventBus.publish

    def recording_publish(self, event):
        published.append((threading.get_ident(), event))
        return publish(self, event)

    monkeypatch.setattr(EventBus, "publish", recording_publish)

    async def scenario():
        async with JobManager() as jobs:
            lesson_id, job_id = jobs.start_lesson(U, node)
            while jobs.jobs[job_id].status not in ("done", "error"):
                await asyncio.sleep(0.005)
            return lesson_id

    lesson_id = run(scenario())
    assert {thread for thread, _ in published} == {threading.get_ident()}
    assert [(e["type"], e.get("stage"), e["status"]) for _, e in published] == [
        ("job", None, "start"),
        ("job", None, "progress"),
        ("lesson", "plan", "start"),
        ("lesson", "tts", "progress"),
        ("lesson", "assemble", "done"),
        ("job", None, "done"),
    ]
    assert {e["lesson_id"] for _, e in published} == {lesson_id}


def test_bus_replays_only_events_after_the_given_id():
    async def scenario():
        async with JobManager() as jobs:
            ids = [jobs.bus.publish({"type": "job", "n": n}) for n in range(3)]
            events = jobs.bus.subscribe(ids[0])
            replayed = [await anext(events), await anext(events)]
            later = jobs.bus.publish({"type": "job", "n": 3})
            live = await anext(events)
            await events.aclose()
            return ids, later, replayed, live

    ids, later, replayed, live = run(scenario())
    assert ids == sorted(ids) and later > ids[-1]
    assert all(isinstance(event["ts"], float) for _, event in [*replayed, live])
    unstamped = [(i, {k: v for k, v in event.items() if k != "ts"}) for i, event in [*replayed, live]]
    assert unstamped == [(ids[1], {"type": "job", "n": 1}), (ids[2], {"type": "job", "n": 2}), (later, {"type": "job", "n": 3})]


def test_every_job_and_lesson_event_carries_its_publish_time(conn, ai):
    ai.delay = 0.2
    node = store.create_node(conn, U, "Stamped")

    async def scenario():
        async with JobManager() as jobs:
            since = jobs.bus.last_id
            _, job_id = jobs.start_lesson(U, node)
            await finish(jobs, job_id)
            replay = jobs.bus.subscribe(since)
            events = [event for _, event in [await anext(replay) for _ in range(5)]]
            await replay.aclose()
            return events

    before = time.time()
    events = run(scenario())
    after = time.time()
    assert [(e["type"], e["status"]) for e in events] == [
        ("job", "start"), ("job", "progress"), ("lesson", "start"), ("lesson", "done"), ("job", "done"),
    ]
    stamps = [e["ts"] for e in events]
    assert all(isinstance(t, float) for t in stamps)
    assert before <= stamps[0] and stamps == sorted(stamps) and stamps[-1] <= after
    assert stamps[3] - stamps[2] >= ai.delay  # a replay keeps the original spacing


@pytest.mark.parametrize("status", ["queued", "running"])
def test_lessons_left_active_by_a_dead_process_are_failed_then_resumable(conn, ai, caplog, status):
    node = store.create_node(conn, U, "Interrupted")
    lesson_id = "0123456789ab"
    lesson_dir = config.LESSONS_DIR / lesson_id
    lesson_dir.mkdir(parents=True)
    (lesson_dir / "context.json").write_text(json.dumps(store.lesson_context(conn, U, node)))
    store.create_lesson(conn, U, lesson_id, node)
    store.set_lesson_status(conn, lesson_id, status)

    async def scenario():
        async with JobManager() as jobs:
            after_start = store.get_lesson(conn, U, lesson_id)
            resumed_id, job_id = jobs.start_lesson(U, node)
            return after_start, resumed_id, await finish(jobs, job_id)

    after_start, resumed_id, end = run(scenario())
    assert after_start["status"] == "failed" and after_start["error"].startswith("interrupted")
    assert any(r.levelno == logging.ERROR and lesson_id in r.getMessage() for r in caplog.records)
    assert resumed_id == lesson_id and end["status"] == "done"
    assert store.get_lesson(conn, U, lesson_id)["status"] == "ready"


def test_a_cancelled_lesson_job_fails_its_lesson_so_it_can_be_resumed_or_deleted(conn, ai, caplog):
    ai.delay = 30  # the first two lessons hold both lesson slots until they are cancelled
    busy_node = store.create_node(conn, U, "Busy")
    running_node = store.create_node(conn, U, "Running")
    queued_node = store.create_node(conn, U, "Queued")

    async def scenario():
        async with JobManager() as jobs:
            _, busy_job = jobs.start_lesson(U, busy_node)
            running, running_job = jobs.start_lesson(U, running_node)
            queued, queued_job = jobs.start_lesson(U, queued_node)
            while ai.running["lesson"] < 2:
                await asyncio.sleep(0.01)
            assert jobs.jobs[queued_job].status == "start"
            seen = {}
            for lesson_id, job_id in ((queued, queued_job), (running, running_job)):
                assert jobs.cancel(job_id) is True
                end = await finish(jobs, job_id)
                lesson = store.get_lesson(conn, U, lesson_id)  # as a client refetching on the error event sees it
                seen[lesson_id] = (end["message"], lesson["status"], lesson["error"])
            jobs.cancel(busy_job)
            await finish(jobs, busy_job)
            ai.delay = 0
            resumed_id, resumed_job = jobs.start_lesson(U, running_node)
            return running, queued, seen, resumed_id, await finish(jobs, resumed_job)

    running, queued, seen, resumed_id, end = run(scenario())
    assert seen == {queued: ("cancelled", "failed", "cancelled"), running: ("cancelled", "failed", "cancelled")}
    assert store.delete_subtree(conn, U, queued_node) == {"deleted": 1}
    assert resumed_id == running and end["status"] == "done"
    assert store.get_lesson(conn, U, running)["status"] == "ready"
    assert not any(r.levelno == logging.ERROR and "without a job" in r.getMessage() for r in caplog.records)


def test_a_job_cancelled_before_it_first_runs_still_ends_with_an_error_event(conn):
    async def never_runs() -> dict:
        raise AssertionError("a job cancelled at start must not run")

    async def scenario():
        async with JobManager() as jobs:
            job_id = jobs.start("placement", "structure", never_runs)
            assert jobs.cancel(job_id) is True  # same event-loop step as start(): the task has not begun
            return await finish(jobs, job_id), jobs.jobs[job_id].status

    end, status = run(scenario())
    assert (end["status"], end["message"], status) == ("error", "cancelled", "error")


def test_startup_fails_placements_and_gradings_left_in_flight_and_logs_them(conn, caplog):
    locating = store.start_placement(conn, U, "topic", "wine")
    waiting = store.start_placement(conn, U, "topic", "finance")
    store.set_placement_status(conn, U, waiting, "awaiting_choice")

    async def scenario():
        async with JobManager():
            pass

    run(scenario())
    assert [tuple(r) for r in conn.execute("SELECT id, status FROM placements ORDER BY id")] == [
        (locating, "failed"), (waiting, "awaiting_choice")]
    assert any(r.levelno == logging.ERROR and f"placement {locating}" in r.getMessage() for r in caplog.records)


def test_only_one_job_runner_per_data_dir():
    async def scenario():
        async with JobManager():
            with pytest.raises(JobsLocked):
                async with JobManager():
                    pass
        async with JobManager():
            pass

    run(scenario())


HANGING_CLAUDE = textwrap.dedent(
    """\
    #!{python}
    import os, subprocess, sys, time
    sys.stdin.read()
    child = subprocess.Popen(["sleep", "30"])
    with open(os.environ["FAKE_CLAUDE_PIDS"], "w") as f:
        f.write(f"{{os.getpid()}} {{child.pid}}")
    time.sleep(30)
    """
)


class Answer(BaseModel):
    text: str


def gone(pid: int, within_s: float = 3.0) -> bool:
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


def test_cancel_kills_the_claude_process_group_and_ends_the_job_as_cancelled(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "claude"
    script.write_text(HANGING_CLAUDE.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    pids = tmp_path / "pids"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CLAUDE_PIDS", str(pids))

    async def scenario():
        async with JobManager() as jobs:
            async def work() -> dict:
                await llm.structured(label="locate", system="s", prompt="p", schema=Answer, interactive=True)
                return {}

            job_id = jobs.start("placement", "structure", work, placement_id=7)
            while not pids.exists() or not pids.read_text():
                await asyncio.sleep(0.02)
            assert jobs.cancel(job_id) is True
            end = await finish(jobs, job_id)
            return end, jobs.cancel(job_id)

    end, again = run(scenario())
    assert (end["kind"], end["status"], end["message"], end["placement_id"]) == ("placement", "error", "cancelled", 7)
    assert again is False
    claude_pid, sleep_pid = map(int, pids.read_text().split())
    assert gone(claude_pid) and gone(sleep_pid)
    (entry,) = [json.loads(line) for line in config.LLM_LOG.read_text().splitlines()]
    assert (entry["label"], entry["ok"], entry["error_kind"]) == ("locate", False, "cancelled")


def test_cancelling_a_queued_job_ends_it_before_its_work_starts():
    ran = []

    async def scenario():
        async with JobManager() as jobs:
            release = asyncio.Event()

            async def first() -> dict:
                await release.wait()
                return {"n": 1}

            async def second() -> dict:
                ran.append("second")
                return {"n": 2}

            a = jobs.start("placement", "structure", first)
            b = jobs.start("placement", "structure", second)
            await asyncio.sleep(0.05)
            assert jobs.jobs[b].status == "start"
            jobs.cancel(b)
            end_b = await finish(jobs, b)
            release.set()
            return end_b, await finish(jobs, a)

    end_b, end_a = run(scenario())
    assert (end_b["status"], end_b["message"]) == ("error", "cancelled") and ran == []
    assert (end_a["status"], end_a["result"]) == ("done", {"n": 1})
