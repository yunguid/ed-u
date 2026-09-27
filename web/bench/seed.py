"""Seed a fresh ed-u data dir with a synthetic library for the galaxy benchmarks and screenshots.

    node web/bench/synth-json.ts stress | EDU_DATA=<dir> uv run python web/bench/seed.py

Reads /api/graph-shaped JSON on stdin. Nodes and links go through edu.store; each node's stage is reproduced with the
rows the store derives it from (a ready lesson for started; a passed basics, advanced or assignment set for learned,
practiced, mastered). Positions stay empty: the galaxy places them on first load. Refuses a data dir that has nodes.
"""

import json
import sys
import time
import uuid

from edu import config, db, store

RUNGS = {"learned": ["basics"], "practiced": ["basics", "advanced"], "mastered": ["basics", "advanced", "assignment"]}


def main() -> None:
    graph = json.load(sys.stdin)
    conn = db.connect()
    if conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]:
        sys.exit(f"{config.DB_PATH} already has nodes; seed an empty data dir")
    user = db.LOCAL_USER
    ids: dict[int, int] = {}
    for n in graph["nodes"]:  # parents precede children in the synthetic order
        parent = None if n["parent_id"] is None else ids[n["parent_id"]]
        ids[n["id"]] = store.create_node(conn, user, n["title"], parent)
    for link in graph["links"]:
        store.add_link(conn, user, ids[link["src_id"]], ids[link["dst_id"]], link["kind"])
    now = time.time()
    with conn:
        for n in graph["nodes"]:
            if n["stage"] == "new":
                continue
            node_id = ids[n["id"]]
            lesson = uuid.uuid4().hex[:12]
            conn.execute(
                "INSERT INTO lessons (id, node_id, kind, status, created_at, updated_at)"
                " VALUES (?, ?, 'concept', 'ready', ?, ?)",
                (lesson, node_id, now, now),
            )
            for rung in RUNGS.get(n["stage"], []):
                set_id = uuid.uuid4().hex[:12]
                conn.execute(
                    "INSERT INTO practice_sets (id, node_id, rung, lesson_id, created_at) VALUES (?, ?, ?, ?, ?)",
                    (set_id, node_id, rung, lesson if rung == "basics" else None, now),
                )
                conn.execute(
                    "INSERT INTO set_results (user_id, set_id, passed, decided_at) VALUES (?, ?, 1, ?)",
                    (user, set_id, now),
                )
    stages = {}
    for n in store.snapshot(conn, user)["nodes"]:
        stages[n["stage"]] = stages.get(n["stage"], 0) + 1
    print(json.dumps({"db": str(config.DB_PATH), "nodes": len(ids), "links": len(graph["links"]), "stages": stages}))


if __name__ == "__main__":
    main()
