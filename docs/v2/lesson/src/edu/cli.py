"""Command line: `edu serve [--port]`, `edu topic <text>`, `edu lesson <node_id>`.

`topic` and `lesson` run the same jobs as the web app without it, printing each event as a JSON line.
"""

import argparse
import asyncio
import json
import logging
import sys

from edu import graph
from edu.jobs import JobManager, JobsLocked

GRACEFUL_SHUTDOWN_S = 3  # open SSE streams never close on their own, so Ctrl+C would otherwise wait forever


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="edu", description="Grow a prerequisite graph of topics and learn each one.")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the web app on http://127.0.0.1:<port>")
    serve.add_argument("--port", type=int, default=8000)
    topic = commands.add_parser("topic", help="add a topic and its prerequisites to the graph")
    topic.add_argument("text", nargs="+")
    lesson = commands.add_parser("lesson", help="generate, resume or retake the lesson for a node")
    lesson.add_argument("node_id", type=int)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.command == "serve":
        import uvicorn

        from edu.server import create_app

        uvicorn.run(create_app(), host="127.0.0.1", port=args.port, timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S)
        return
    try:
        ok = asyncio.run(_run_job(args))
    except (JobsLocked, graph.NotFound) as exc:
        sys.exit(f"edu: {exc}")
    sys.exit(0 if ok else 1)


async def _run_job(args: argparse.Namespace) -> bool:
    async with JobManager() as jobs:
        if args.command == "topic":
            job_id = jobs.start_curriculum(focus_text=" ".join(args.text), node_id=None, direction="topic")
        else:
            lesson_id, job_id = jobs.start_lesson(args.node_id)
            if job_id is None:
                print(json.dumps({"lesson_id": lesson_id, "status": "ready"}))
                return True
        async for event in jobs.follow(job_id):
            print(json.dumps(event), flush=True)
        return jobs.jobs[job_id].status == "done"
