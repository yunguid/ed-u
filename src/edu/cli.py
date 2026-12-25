"""Command line: `edu serve [--port]`, `edu lesson <node_id>`, `edu topic "<text>"`.

`lesson` and `topic` run the same jobs as the web app without it (they need the data dir's job lock, so not while
`edu serve` runs on it), printing each event as a JSON line.
- `lesson` exits 0 once the lesson is ready, 1 when its generation fails.
- `topic` runs a placement and follows its jobs to the end, including the cross-link pass after a new branch (exiting
  earlier would cancel it and lose the links). Exit 0 when it is applied, 2 when it waits for the learner's choice
  (an umbrella, or low confidence: the awaiting_choice event carries the card; choose in the web app), 1 when it
  failed.
"""

import argparse
import asyncio
import contextlib
import fcntl
import json
import logging
import sys

from edu import config, db, placement, store
from edu.jobs import LIVE, JobManager, JobsLocked

GRACEFUL_SHUTDOWN_S = 3  # open SSE streams never close on their own, so Ctrl+C would otherwise wait forever


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="edu", description="A personal encyclopedia; every topic can become a lesson.")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the web app on http://127.0.0.1:<port>")
    serve.add_argument("--port", type=int, default=8000)
    lesson = commands.add_parser("lesson", help="generate, resume or retake the lesson for a node")
    lesson.add_argument("node_id", type=int)
    topic = commands.add_parser("topic", help="add a topic to the library: Claude places it and writes its branch")
    topic.add_argument("text", help="what to learn, with any personal context")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.command == "serve":
        import uvicorn

        from edu.server import create_app

        try:
            lock_path = config.DATA_DIR / "jobs.lock"
            if lock_path.exists():
                with lock_path.open("a+") as lock_file:
                    try:
                        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        raise JobsLocked(f"another edu process is already running jobs on {config.DATA_DIR}") from None
            uvicorn.run(create_app(), host="127.0.0.1", port=args.port, timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S)
        except JobsLocked as exc:
            sys.exit(f"edu: {exc}")
        return
    try:
        if args.command == "lesson":
            code = 0 if asyncio.run(_run_lesson(args.node_id)) else 1
        else:
            code = asyncio.run(_run_topic(args.text))
    except (JobsLocked, store.NotFound) as exc:
        sys.exit(f"edu: {exc}")
    sys.exit(code)


async def _run_lesson(node_id: int) -> bool:
    async with JobManager() as jobs:
        lesson_id, job_id = jobs.start_lesson(db.LOCAL_USER, node_id)
        if job_id is None:
            print(json.dumps({"lesson_id": lesson_id, "status": "ready"}))
            return True
        async for event in jobs.follow(job_id):
            print(json.dumps(event), flush=True)
        return jobs.jobs[job_id].status == "done"


async def _run_topic(text: str) -> int:
    async with JobManager() as jobs:
        since = jobs.bus.last_id
        placement_id, _ = placement.start_topic(jobs, db.LOCAL_USER, text)
        live: set[str] = set()  # this placement's jobs that have not ended (the link pass starts before the branch ends)
        async with contextlib.aclosing(jobs.bus.subscribe(since)) as events:
            async for _, event in events:
                if event.get("placement_id") != placement_id:
                    continue
                print(json.dumps(event), flush=True)
                if event["type"] != "job":
                    continue
                if event["status"] in LIVE:
                    live.add(event["job_id"])
                else:
                    live.discard(event["job_id"])
                if not live:
                    break
        with contextlib.closing(db.connect()) as conn:
            status = placement.detail(conn, db.LOCAL_USER, placement_id)["status"]
    if status == "awaiting_choice":
        print(f"edu: placement {placement_id} is waiting for your choice (the card is in the last event): "
              "choose in the web app", file=sys.stderr)
        return 2
    return 0 if status == "applied" else 1
