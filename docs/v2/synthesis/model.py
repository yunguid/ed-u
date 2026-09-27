"""Prototype of the v2 library store (edu.store), run against schema.sql. Synthesis deltas vs the data-model
track: positions are insert-only (place_positions), a move clears the moved subtree's positions so the client
re-places it, hue replaces pinned, placements start in 'locating'.

Contracts:
- The library is a forest: parent_id NULL = top-level subject. depth, stage and rollups are derived on read.
- Stage per (user, node): 0 new, 1 started (the node has a lesson or practice set), 2 learned (a basics set
  passed), 3 practiced (an advanced set passed), 4 mastered (an assignment passed).
- rollup of a node = counts over its subtree including itself: total, and how many are at >= each stage.
- links: builds_on means src builds on dst; related is stored once with src_id < dst_id. A link may not join a
  node to its own ancestor or descendant, may not duplicate a pair, and builds_on links stay acyclic.
- apply_ops runs a placement's ops in one transaction: create/move failures abort it (the placement step's
  checker should have caught them); a bad link is skipped and reported in "rejected" (links are soft).
- undo_placement moves moved nodes back before deleting created ones, so an undone umbrella never cascades into
  the subjects it had adopted.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()
SCHEMA_VERSION = 2
LOCAL_USER = 1
RUNG_STAGE = {"basics": 2, "advanced": 3, "assignment": 4}
STAGES = ("new", "started", "learned", "practiced", "mastered")
ACTIVE_LESSON = ("queued", "running")
GATE_MCQ_ACCURACY = 0.75


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


# ---------------------------------------------------------------- connection


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0 and conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'edges'").fetchone():
        conn.close()
        raise RuntimeError(f"{path} is a v1 database; move the data directory aside (v1 data is test-only)")
    with conn:
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.execute(
            "INSERT OR IGNORE INTO users (id, handle, created_at) VALUES (?, 'local', ?)", (LOCAL_USER, time.time())
        )
    return conn


# ---------------------------------------------------------------- reads


def _node(conn: sqlite3.Connection, user_id: int, node_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM nodes WHERE id = ? AND user_id = ?", (node_id, user_id)).fetchone()
    if row is None:
        raise NotFound(f"node {node_id} not found")
    return row


def stages(conn: sqlite3.Connection, user_id: int) -> dict[int, int]:
    """Stage rank (index into STAGES) of every node that is past 'new'."""
    out: dict[int, int] = {}
    for (node_id,) in conn.execute(
        "SELECT node_id FROM lessons JOIN nodes n ON n.id = node_id AND n.user_id = :u"
        " UNION SELECT node_id FROM practice_sets JOIN nodes n ON n.id = node_id AND n.user_id = :u",
        {"u": user_id},
    ):
        out[node_id] = 1
    for r in conn.execute(
        "SELECT ps.node_id, ps.rung FROM set_results r JOIN practice_sets ps ON ps.id = r.set_id"
        " WHERE r.user_id = ? AND r.passed = 1",
        (user_id,),
    ):
        out[r["node_id"]] = max(out.get(r["node_id"], 0), RUNG_STAGE[r["rung"]])
    return out


def rollups(parent: dict[int, int | None], stage: dict[int, int]) -> tuple[dict[int, int], dict[int, list[int]]]:
    """(depth, counts) for every node; counts[i] = [total, >=started, >=learned, >=practiced, >=mastered]."""
    children: dict[int | None, list[int]] = defaultdict(list)
    for n, p in parent.items():
        children[p].append(n)
    depth: dict[int, int] = {}
    order: list[int] = []
    stack = [(r, 0) for r in children[None]]
    while stack:
        n, d = stack.pop()
        depth[n] = d
        order.append(n)
        stack.extend((c, d + 1) for c in children[n])
    counts = {}
    for n in reversed(order):  # children before parents
        s = stage.get(n, 0)
        c = [1, s >= 1, s >= 2, s >= 3, s >= 4]
        for ch in children[n]:
            cc = counts[ch]
            for i in range(5):
                c[i] += cc[i]
        counts[n] = [int(v) for v in c]
    return depth, counts


def snapshot(conn: sqlite3.Connection, user_id: int) -> dict:
    """GET /api/graph: every node with depth, stage, latest lesson and rollup, plus every link."""
    rows = conn.execute(
        "SELECT id, parent_id, ord, title, summary, difficulty, expandable, x, y, hue"
        " FROM nodes WHERE user_id = ? ORDER BY parent_id, ord, id",
        (user_id,),
    ).fetchall()
    stage = stages(conn, user_id)
    depth, counts = rollups({r["id"]: r["parent_id"] for r in rows}, stage)
    latest: dict[int, dict] = {}
    for r in conn.execute(
        "SELECT l.id, l.node_id, l.kind, l.status, l.stage, l.error, sr.passed AS gate"
        " FROM lessons l JOIN nodes n ON n.id = l.node_id AND n.user_id = :u"
        " LEFT JOIN practice_sets ps ON ps.lesson_id = l.id"
        " LEFT JOIN set_results sr ON sr.set_id = ps.id AND sr.user_id = :u"
        " ORDER BY l.created_at, l.rowid",
        {"u": user_id},
    ):
        latest[r["node_id"]] = {
            "id": r["id"], "kind": r["kind"], "status": r["status"], "stage": r["stage"], "error": r["error"],
            "gate_failed": r["gate"] == 0,
        }
    nodes = [
        {
            **dict(r),
            "expandable": bool(r["expandable"]),
            "depth": depth[r["id"]],
            "stage": STAGES[stage.get(r["id"], 0)],
            "lesson": latest.get(r["id"]),
            "rollup": dict(zip(("total", "started", "learned", "practiced", "mastered"), counts[r["id"]])),
        }
        for r in rows
    ]
    links = [
        dict(r)
        for r in conn.execute(
            "SELECT l.id, l.src_id, l.dst_id, l.kind, l.why FROM links l"
            " JOIN nodes n ON n.id = l.src_id AND n.user_id = ? ORDER BY l.id",
            (user_id,),
        )
    ]
    return {"nodes": nodes, "links": links}


def subtree_ids(conn: sqlite3.Connection, node_id: int) -> list[int]:
    return [
        r[0]
        for r in conn.execute(
            "WITH RECURSIVE sub(id) AS (SELECT ? UNION ALL SELECT n.id FROM nodes n JOIN sub ON n.parent_id = sub.id)"
            " SELECT id FROM sub",
            (node_id,),
        )
    ]


def ancestor_ids(conn: sqlite3.Connection, node_id: int) -> list[int]:
    """Parent first, root last."""
    return [
        r[0]
        for r in conn.execute(
            "WITH RECURSIVE up(id, k) AS (SELECT parent_id, 1 FROM nodes WHERE id = ?"
            " UNION ALL SELECT n.parent_id, up.k + 1 FROM nodes n JOIN up ON n.id = up.id)"
            " SELECT id FROM up WHERE id IS NOT NULL ORDER BY k",
            (node_id,),
        )
    ]


def subtree_rollup(conn: sqlite3.Connection, user_id: int, node_id: int) -> dict:
    """One node's rollup without loading the library (GET /api/nodes/{id})."""
    _node(conn, user_id, node_id)
    ids = subtree_ids(conn, node_id)
    stage = stages(conn, user_id)
    s = [stage.get(i, 0) for i in ids]
    return {"total": len(ids), **{name: sum(v >= k for v in s) for k, name in enumerate(STAGES) if k}}


def lesson_context(conn: sqlite3.Connection, user_id: int, node_id: int) -> dict:
    """context.json for the lesson planner: where the node sits, what it builds on, what the learner knows."""
    node = _node(conn, user_id, node_id)
    rows = {r["id"]: r for r in conn.execute(
        "SELECT id, parent_id, title, summary, learner_context FROM nodes WHERE user_id = ?", (user_id,))}
    stage = stages(conn, user_id)

    def path(i: int) -> list[int]:
        out = []
        while rows[i]["parent_id"] is not None:
            i = rows[i]["parent_id"]
            out.append(i)
        return out[::-1]

    def brief(i: int, **extra) -> dict:
        return {"id": i, "title": rows[i]["title"], "stage": STAGES[stage.get(i, 0)], **extra}

    def where(i: int) -> str:
        return " > ".join(rows[a]["title"] for a in path(i))

    up = path(node_id)
    children = [r for r in rows.values() if r["parent_id"] == node_id]
    links = conn.execute("SELECT * FROM links WHERE src_id = :n OR dst_id = :n ORDER BY id", {"n": node_id}).fetchall()
    return {
        "node": {k: node[k] for k in ("id", "title", "summary", "difficulty")},
        "lesson_kind": "overview" if children else "concept",
        "path": [{"id": a, "title": rows[a]["title"], "summary": rows[a]["summary"]} for a in up],
        "learner_context": [rows[i]["learner_context"] for i in [node_id, *reversed(up)] if rows[i]["learner_context"]],
        "children": [brief(c["id"], summary=c["summary"]) for c in children],
        "siblings": [brief(r["id"]) for r in rows.values() if r["parent_id"] == node["parent_id"] and r["id"] != node_id],
        "builds_on": [brief(l["dst_id"], summary=rows[l["dst_id"]]["summary"], path=where(l["dst_id"]), why=l["why"])
                      for l in links if l["kind"] == "builds_on" and l["src_id"] == node_id],
        "built_on_by": [brief(l["src_id"], path=where(l["src_id"]))
                        for l in links if l["kind"] == "builds_on" and l["dst_id"] == node_id],
        "related": [brief(o, path=where(o), why=l["why"]) for l in links if l["kind"] == "related"
                    for o in [l["dst_id"] if l["src_id"] == node_id else l["src_id"]]],
    }


# ---------------------------------------------------------------- writes: structure


def _insert_node(conn, user_id, parent_id, title, summary="", difficulty=2, learner_context="", ord=None,
                 placement_id=None) -> int:
    if ord is None:
        ord = conn.execute(
            "SELECT COALESCE(MAX(ord) + 1, 0) FROM nodes WHERE user_id = ? AND parent_id IS ?", (user_id, parent_id)
        ).fetchone()[0]
    try:
        cur = conn.execute(
            "INSERT INTO nodes (user_id, parent_id, ord, title, summary, difficulty, learner_context, placement_id,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, parent_id, ord, title.strip(), summary.strip(), difficulty, learner_context.strip(),
             placement_id, time.time()),
        )
    except sqlite3.IntegrityError as e:
        raise Conflict(f"cannot create {title!r} under {parent_id}: {e}") from e
    return cur.lastrowid


def _check_move(conn, user_id, node_id, new_parent_id) -> None:
    _node(conn, user_id, node_id)
    if new_parent_id is None:
        return
    _node(conn, user_id, new_parent_id)
    if new_parent_id == node_id or node_id in ancestor_ids(conn, new_parent_id):
        raise Conflict(f"cannot move node {node_id} into its own subtree")


def move_node(conn: sqlite3.Connection, user_id: int, node_id: int, new_parent_id: int | None,
              ord: int | None = None) -> None:
    """Re-parent a node (and so its whole subtree). O(depth): only the moved row changes."""
    with conn:
        _move(conn, user_id, node_id, new_parent_id, ord)


def _move(conn, user_id, node_id, new_parent_id, ord=None) -> int | None:
    _check_move(conn, user_id, node_id, new_parent_id)
    old = conn.execute("SELECT parent_id FROM nodes WHERE id = ?", (node_id,)).fetchone()[0]
    if ord is None:
        ord = conn.execute(
            "SELECT COALESCE(MAX(ord) + 1, 0) FROM nodes WHERE user_id = ? AND parent_id IS ?", (user_id, new_parent_id)
        ).fetchone()[0]
    conn.execute("UPDATE nodes SET parent_id = ?, ord = ? WHERE id = ?", (new_parent_id, ord, node_id))
    _clear_positions(conn, node_id)
    return old


def add_link(conn: sqlite3.Connection, user_id: int, src: int, dst: int, kind: str, why: str = "",
             placement_id: int | None = None) -> int:
    with conn:
        return _add_link(conn, user_id, src, dst, kind, why, placement_id)


def _add_link(conn, user_id, src, dst, kind, why="", placement_id=None) -> int:
    if kind not in ("builds_on", "related"):
        raise Conflict(f"unknown link kind {kind!r}")
    _node(conn, user_id, src)
    _node(conn, user_id, dst)
    if src == dst:
        raise Conflict("a node cannot link to itself")
    if src in ancestor_ids(conn, dst) or dst in ancestor_ids(conn, src):
        raise Conflict(f"{src} and {dst} are already joined by the tree (ancestor and descendant)")
    if kind == "related" and src > dst:
        src, dst = dst, src
    if kind == "builds_on" and conn.execute(
        "WITH RECURSIVE r(id) AS (SELECT :dst UNION SELECT l.dst_id FROM links l JOIN r ON l.src_id = r.id"
        " WHERE l.kind = 'builds_on') SELECT 1 FROM r WHERE id = :src LIMIT 1",
        {"src": src, "dst": dst},
    ).fetchone():
        raise Conflict(f"{src} builds_on {dst} would close a builds_on cycle")
    try:
        cur = conn.execute(
            "INSERT INTO links (src_id, dst_id, kind, why, placement_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (src, dst, kind, why.strip(), placement_id, time.time()),
        )
    except sqlite3.IntegrityError as e:
        raise Conflict(f"{src} and {dst} are already linked") from e
    return cur.lastrowid


def delete_subtree(conn: sqlite3.Connection, user_id: int, node_id: int) -> dict:
    """Delete a node and everything under it (cascade). 409 while a lesson in the subtree is being generated."""
    _node(conn, user_id, node_id)
    ids = subtree_ids(conn, node_id)
    marks = ",".join("?" * len(ids))
    busy = conn.execute(
        f"SELECT id FROM lessons WHERE node_id IN ({marks}) AND status IN (?, ?) LIMIT 1", (*ids, *ACTIVE_LESSON)
    ).fetchone()
    if busy:
        raise Conflict(f"lesson {busy[0]} in this subtree is being generated")
    with conn:
        conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
    return {"deleted": len(ids)}


def place_positions(conn: sqlite3.Connection, user_id: int, positions: list[dict]) -> list[dict]:
    """POST /api/layout. Insert-only: a node that already has a position keeps it (a second tab that placed the
    same new nodes adopts the first write); hue is only filled when empty. Returns the stored rows."""
    with conn:
        conn.executemany(
            "UPDATE nodes SET x = COALESCE(x, :x), y = COALESCE(y, :y), hue = COALESCE(hue, :hue)"
            " WHERE id = :id AND user_id = :u",
            [{"hue": None, **p, "u": user_id} for p in positions],
        )
    ids = [p["id"] for p in positions]
    marks = ",".join("?" * len(ids))
    return [dict(r) for r in conn.execute(
        f"SELECT id, x, y, hue FROM nodes WHERE user_id = ? AND id IN ({marks}) ORDER BY id", (user_id, *ids))]


def _clear_positions(conn, node_id) -> None:
    """A moved subtree is re-placed by the client under its new parent (galaxy insert); its old spot stays empty."""
    ids = subtree_ids(conn, node_id)
    conn.executemany("UPDATE nodes SET x = NULL, y = NULL WHERE id = ?", [(i,) for i in ids])


# ---------------------------------------------------------------- writes: placements


def start_placement(conn, user_id: int, kind: str, text: str, anchor_id: int | None = None) -> int:
    now = time.time()
    with conn:
        return conn.execute(
            "INSERT INTO placements (user_id, kind, text, anchor_id, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'locating', ?, ?)",
            (user_id, kind, text, anchor_id, now, now),
        ).lastrowid


def apply_ops(conn: sqlite3.Connection, user_id: int, placement_id: int, ops: list[dict], *,
              decision: dict | None = None, focus: int | str | None = None) -> dict:
    """Ops: {"op":"create","key","parent","title","summary","difficulty","learner_context"} (parent: node id,
    a key created earlier in the list, or None), {"op":"move","id","to"}, {"op":"link","src","dst","kind","why"}.
    Returns {"key_to_id", "created", "moved", "links", "rejected", "focus_id"}."""
    key_to_id: dict[str, int] = {}

    def resolve(ref):
        if ref is None or isinstance(ref, int):
            return ref
        if ref not in key_to_id:
            raise Conflict(f"unknown key {ref!r}")
        return key_to_id[ref]

    applied, created, moved, links, rejected = [], [], [], [], []
    with conn:
        for op in ops:
            if op["op"] == "create":
                if op["key"] in key_to_id:
                    raise Conflict(f"key {op['key']!r} is created twice")
                parent = resolve(op["parent"])
                if parent is not None:
                    _node(conn, user_id, parent)
                nid = _insert_node(conn, user_id, parent, op["title"], op.get("summary", ""), op.get("difficulty", 2),
                                   op.get("learner_context", ""), op.get("ord"), placement_id)
                key_to_id[op["key"]] = nid
                created.append(nid)
                applied.append({"op": "create", "id": nid})
            elif op["op"] == "move":
                to = resolve(op["to"])
                old = _move(conn, user_id, op["id"], to)
                moved.append(op["id"])
                applied.append({"op": "move", "id": op["id"], "from": old, "to": to})
            elif op["op"] == "link":
                try:
                    lid = _add_link(conn, user_id, resolve(op["src"]), resolve(op["dst"]), op["kind"],
                                    op.get("why", ""), placement_id)
                except (Conflict, NotFound) as e:
                    rejected.append({**op, "reason": str(e)})
                    continue
                links.append(lid)
                applied.append({"op": "link", "id": lid})
            else:
                raise Conflict(f"unknown op {op['op']!r}")
        focus_id = resolve(focus) if focus is not None else (created[0] if created else None)
        conn.execute(
            "UPDATE placements SET status = 'applied', ops = ?, decision = ?, focus_id = ?, updated_at = ?"
            " WHERE id = ? AND user_id = ?",
            (json.dumps(applied), json.dumps(decision or {}), focus_id, time.time(), placement_id, user_id),
        )
    return {"key_to_id": key_to_id, "created": created, "moved": moved, "links": links, "rejected": rejected,
            "focus_id": focus_id}


def undo_placement(conn: sqlite3.Connection, user_id: int, placement_id: int) -> None:
    """Reverse an applied placement. 409 when later work depends on it: a created node has a lesson or practice
    set in its subtree, another placement or the learner put nodes under it, or a moved node was moved again."""
    row = conn.execute("SELECT * FROM placements WHERE id = ? AND user_id = ?", (placement_id, user_id)).fetchone()
    if row is None:
        raise NotFound(f"placement {placement_id} not found")
    if row["status"] != "applied":
        raise Conflict(f"placement {placement_id} is {row['status']}")
    ops = json.loads(row["ops"])
    created = [o["id"] for o in ops if o["op"] == "create"]
    moves = [o for o in ops if o["op"] == "move"]
    for o in moves:
        now = conn.execute("SELECT parent_id FROM nodes WHERE id = ?", (o["id"],)).fetchone()
        if now is None or now[0] != o["to"]:
            raise Conflict(f"node {o['id']} was moved or deleted since placement {placement_id}")
    adopted = {d for o in moves for d in subtree_ids(conn, o["id"])}  # goes back with its subject
    for nid in set(created) & {r[0] for r in conn.execute("SELECT id FROM nodes WHERE placement_id = ?", (placement_id,))}:
        for d in subtree_ids(conn, nid):
            if d in adopted:
                continue
            if d not in created:
                raise Conflict(f"node {d} was added under node {nid} after placement {placement_id}")
            if conn.execute("SELECT 1 FROM lessons WHERE node_id = :d UNION ALL"
                            " SELECT 1 FROM practice_sets WHERE node_id = :d", {"d": d}).fetchone():
                raise Conflict(f"node {d} has lessons or practice; delete it explicitly instead")
    with conn:
        for o in reversed(moves):
            conn.execute("UPDATE nodes SET parent_id = ? WHERE id = ?", (o["from"], o["id"]))
            _clear_positions(conn, o["id"])
        conn.execute("DELETE FROM links WHERE placement_id = ?", (placement_id,))
        conn.executemany("DELETE FROM nodes WHERE id = ?", [(n,) for n in reversed(created)])
        conn.execute("UPDATE placements SET status = 'undone', updated_at = ? WHERE id = ?", (time.time(), placement_id))


# ---------------------------------------------------------------- practice ladder


def import_lesson_set(conn: sqlite3.Connection, lesson_id: str, set_id: str, manifest: dict, answer_key: dict,
                      final_question: dict) -> str:
    """When a lesson becomes ready: its checkpoints and final question become the node's basics set."""
    node_id = conn.execute("SELECT node_id FROM lessons WHERE id = ?", (lesson_id,)).fetchone()[0]
    with conn:
        conn.execute(
            "INSERT INTO practice_sets (id, node_id, rung, lesson_id, created_at) VALUES (?, ?, 'basics', ?, ?)",
            (set_id, node_id, lesson_id, time.time()),
        )
        items = [
            (set_id, c["id"], i, "prediction" if c["kind"] == "prediction" else "mcq",
             json.dumps({k: c[k] for k in ("question", "options", "time", "rewatch_scene")}),
             json.dumps(answer_key[c["id"]]))
            for i, c in enumerate(manifest["checkpoints"])
        ]
        items.append((set_id, "final", len(items), "written", json.dumps({"question": final_question["question"]}),
                      json.dumps(final_question)))
        conn.executemany(
            "INSERT INTO practice_items (set_id, local_id, ord, kind, prompt, answer_key) VALUES (?, ?, ?, ?, ?, ?)",
            items,
        )
    return set_id


def record_graded_attempt(conn, user_id: int, item_id: int, answer: dict, score: float, passed: bool,
                          grade: dict, meta: dict | None = None) -> tuple[int, bool]:
    """Insert a graded attempt; returns (attempt_id, first) where first = no earlier graded attempt."""
    now = time.time()
    with conn:
        first = conn.execute(
            "SELECT 1 FROM attempts WHERE user_id = ? AND item_id = ? AND status = 'graded' LIMIT 1", (user_id, item_id)
        ).fetchone() is None
        aid = conn.execute(
            "INSERT INTO attempts (user_id, item_id, answer, meta, status, score, passed, grade, created_at, graded_at)"
            " VALUES (?, ?, ?, ?, 'graded', ?, ?, ?, ?, ?)",
            (user_id, item_id, json.dumps(answer), json.dumps(meta or {}), score, int(passed), json.dumps(grade),
             now, now),
        ).lastrowid
    return aid, first


def decide_basics_gate(conn, user_id: int, set_id: str, final_attempt_id: int) -> dict:
    """v1's lesson gate, on the set: first-attempt accuracy over every scored MCQ (unanswered = wrong) >= 0.75
    and the first graded final answer passed. Recorded once; a later call returns the recorded decision."""
    firsts = conn.execute(
        "SELECT i.kind, i.local_id, a.passed FROM practice_items i LEFT JOIN attempts a ON a.id = ("
        "  SELECT MIN(id) FROM attempts WHERE item_id = i.id AND user_id = :u AND status = 'graded')"
        " WHERE i.set_id = :s",
        {"u": user_id, "s": set_id},
    ).fetchall()
    mcq = [bool(r["passed"]) for r in firsts if r["kind"] == "mcq"]  # unanswered: passed is NULL -> wrong
    accuracy = sum(mcq) / len(mcq) if mcq else None
    final_passed = any(r["local_id"] == "final" and r["passed"] for r in firsts)
    passed = final_passed and (accuracy is None or accuracy >= GATE_MCQ_ACCURACY)
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO set_results (user_id, set_id, passed, detail, decided_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, set_id, int(passed), json.dumps({"mcq_accuracy": accuracy, "attempt_id": final_attempt_id}),
             time.time()),
        )
    r = conn.execute("SELECT passed, detail FROM set_results WHERE user_id = ? AND set_id = ?", (user_id, set_id)).fetchone()
    return {"passed": bool(r["passed"]), **json.loads(r["detail"])}
