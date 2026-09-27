"""The prerequisite DAG, its derived states and mastery, curriculum proposals, and lesson records.

Contracts other modules rely on:

- An edge {src, dst} means src is a prerequisite of dst. An edge that would close a cycle raises CycleError.
- primary_parent_id (display tree only) is always one of the node's prerequisites, or null when it has none.
  The first prerequisite a node gets becomes its primary parent (for a proposal: the first listed prereq that
  was linked). When that edge goes away, the earliest remaining prerequisite takes over.
- Node state, derived on every read: `learned` if any lesson_passed event, else `in_progress` if the node has a
  lesson, else `ready` if every prerequisite is learned (including no prerequisites), else `not_ready`.
- mastery is null until the node has checkpoint/final events. mcq_accuracy is first-attempt accuracy over the
  answered `check` checkpoints, final_score the best graded final answer, passed whether any lesson passed.
- snapshot(conn) is both the GET /api/graph payload and the `graph_snapshot` given to edu.curriculum.propose:
  {"nodes": [{id, title, summary, learning_goals, state, primary_parent_id, origin,
              lesson: {id, status, stage, error, gate_failed} | null,
              mastery: {mcq_accuracy, final_score, passed} | null}],
   "edges": [{src, dst}]}
  lesson is the node's latest lesson; gate_failed is gate_failed() for it (POST lesson would start a retake).
- apply_proposal: a key of the form "n<digits>" always means the existing node with that id, both in
  prereq_keys and as a ProposedNode.key (listing an existing node lets the proposal add prerequisites to it);
  new nodes must use any other key. A proposed title that matches an existing node after normalize_title
  reuses that node. Unknown keys and cycle-forming edges are skipped and reported in "rejected".
- data/lessons/<lesson_id>/context.json is lesson_context(): {"node": {id, title, summary, learning_goals},
  "ancestors": [{id, title, summary, state, depth}] (all transitive prerequisites, depth 1 = direct, sorted
  by depth), "dependents": [{id, title}] (direct dependents)}.
- Lesson gate (checked by the server after grading): check_accuracy over every `check` checkpoint in the
  answer key (unanswered ones count as wrong) >= GATE_MCQ_ACCURACY, and GradeResult.passed. A lesson with no
  `check` checkpoints has accuracy None and is gated by the final answer alone.
"""

import json
import re
import sqlite3
import time
from collections import defaultdict
from collections.abc import Iterable

from edu.schemas import CurriculumProposal

GATE_MCQ_ACCURACY = 0.75
EXISTING_KEY = re.compile(r"n(\d+)")
ACTIVE_LESSON = ("queued", "running")


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


class CycleError(Conflict):
    pass


def normalize_title(title: str) -> str:
    return " ".join(re.findall(r"\w+", title.casefold()))


def get_node(conn: sqlite3.Connection, node_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
    if row is None:
        raise NotFound(f"node {node_id} not found")
    return row


def add_node(
    conn: sqlite3.Connection,
    *,
    title: str,
    summary: str = "",
    learning_goals: Iterable[str] = (),
    prereq_ids: Iterable[int] = (),
    origin: str = "user",
) -> int:
    """Create a node with the given prerequisites; the first one becomes its primary parent."""
    prereq_ids = list(dict.fromkeys(prereq_ids))
    for p in prereq_ids:
        get_node(conn, p)
    with conn:
        node_id = _insert_node(conn, title, summary, learning_goals, origin)
        for p in prereq_ids:
            _insert_edge(conn, p, node_id)
    return node_id


def delete_node(conn: sqlite3.Connection, node_id: int) -> None:
    """Delete a node and its edges; its dependents fall back to their next prerequisite as primary parent."""
    get_node(conn, node_id)
    busy = conn.execute(
        "SELECT id FROM lessons WHERE node_id = ? AND status IN (?, ?)", (node_id, *ACTIVE_LESSON)
    ).fetchone()
    if busy is not None:
        raise Conflict(f"node {node_id} has lesson {busy['id']} being generated")
    with conn:
        dependents = [r["dst"] for r in conn.execute("SELECT dst FROM edges WHERE src = ?", (node_id,))]
        conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
        for d in dependents:
            _repair_primary(conn, d)


def add_edge(conn: sqlite3.Connection, src: int, dst: int) -> None:
    get_node(conn, src)
    get_node(conn, dst)
    with conn:
        _insert_edge(conn, src, dst)


def delete_edge(conn: sqlite3.Connection, src: int, dst: int) -> None:
    with conn:
        if conn.execute("DELETE FROM edges WHERE src = ? AND dst = ?", (src, dst)).rowcount == 0:
            raise NotFound(f"edge {src} -> {dst} not found")
        _repair_primary(conn, dst)


def ancestors(conn: sqlite3.Connection, node_id: int) -> list[tuple[int, int]]:
    """All transitive prerequisites as (id, depth), depth being the shortest distance (1 = direct)."""
    rows = conn.execute(
        """
        WITH RECURSIVE up(id, depth) AS (
            SELECT src, 1 FROM edges WHERE dst = :n
            UNION
            SELECT e.src, up.depth + 1 FROM edges e JOIN up ON e.dst = up.id
        )
        SELECT id, MIN(depth) AS depth FROM up GROUP BY id ORDER BY depth, id
        """,
        {"n": node_id},
    )
    return [(r["id"], r["depth"]) for r in rows]


def node_states(conn: sqlite3.Connection) -> dict[int, str]:
    learned = {r[0] for r in conn.execute("SELECT DISTINCT node_id FROM events WHERE type = 'lesson_passed'")}
    has_lesson = {r[0] for r in conn.execute("SELECT DISTINCT node_id FROM lessons")}
    prereqs: dict[int, list[int]] = defaultdict(list)
    for r in conn.execute("SELECT src, dst FROM edges"):
        prereqs[r["dst"]].append(r["src"])
    states = {}
    for (node_id,) in conn.execute("SELECT id FROM nodes"):
        if node_id in learned:
            states[node_id] = "learned"
        elif node_id in has_lesson:
            states[node_id] = "in_progress"
        elif all(p in learned for p in prereqs[node_id]):
            states[node_id] = "ready"
        else:
            states[node_id] = "not_ready"
    return states


def mastery(conn: sqlite3.Connection) -> dict[int, dict]:
    answered: dict[int, int] = defaultdict(int)
    correct: dict[int, int] = defaultdict(int)
    best_final: dict[int, float] = {}
    passed: set[int] = set()
    active: set[int] = set()
    rows = conn.execute(
        "SELECT node_id, type, payload FROM events"
        " WHERE type IN ('checkpoint_answered', 'final_graded', 'lesson_passed') ORDER BY id"
    )
    for r in rows:
        node_id, payload = r["node_id"], json.loads(r["payload"])
        active.add(node_id)
        if r["type"] == "checkpoint_answered" and payload["kind"] == "check":
            answered[node_id] += 1
            correct[node_id] += bool(payload["correct"])
        elif r["type"] == "final_graded":
            best_final[node_id] = max(best_final.get(node_id, 0.0), payload["score"])
        elif r["type"] == "lesson_passed":
            passed.add(node_id)
    return {
        n: {
            "mcq_accuracy": correct[n] / answered[n] if answered[n] else None,
            "final_score": best_final.get(n),
            "passed": n in passed,
        }
        for n in active
    }


def snapshot(conn: sqlite3.Connection) -> dict:
    states = node_states(conn)
    scores = mastery(conn)
    latest = {
        r["node_id"]: {"id": r["id"], "status": r["status"], "stage": r["stage"], "error": r["error"]}
        for r in conn.execute("SELECT * FROM lessons ORDER BY created_at, rowid")
    }
    for lesson in latest.values():
        lesson["gate_failed"] = gate_failed(conn, lesson["id"])
    nodes = [
        {
            "id": r["id"],
            "title": r["title"],
            "summary": r["summary"],
            "learning_goals": json.loads(r["learning_goals"]),
            "state": states[r["id"]],
            "primary_parent_id": r["primary_parent_id"],
            "origin": r["origin"],
            "lesson": latest.get(r["id"]),
            "mastery": scores.get(r["id"]),
        }
        for r in conn.execute("SELECT * FROM nodes ORDER BY id")
    ]
    edges = [{"src": r["src"], "dst": r["dst"]} for r in conn.execute("SELECT src, dst FROM edges ORDER BY id")]
    return {"nodes": nodes, "edges": edges}


def node_view(conn: sqlite3.Connection, node_id: int) -> dict:
    get_node(conn, node_id)
    return next(n for n in snapshot(conn)["nodes"] if n["id"] == node_id)


def apply_proposal(conn: sqlite3.Connection, proposal: CurriculumProposal) -> dict:
    """Merge a proposal into the graph in one transaction.

    Returns {"focus_id", "created": [ids], "key_to_id": {key: id}, "rejected": [{"node", "prereq", "reason"}]}.
    Raises ValueError for a malformed proposal (repeated keys, empty titles, unresolvable focus_key).
    """
    keys = [n.key for n in proposal.nodes]
    repeated = sorted({k for k in keys if keys.count(k) > 1})
    if repeated:
        raise ValueError(f"proposal repeats keys: {', '.join(repeated)}")
    if any(not normalize_title(n.title) for n in proposal.nodes if not EXISTING_KEY.fullmatch(n.key)):
        raise ValueError("proposal has a node with an empty title")
    rows = conn.execute("SELECT id, title FROM nodes ORDER BY id").fetchall()
    existing = {r["id"] for r in rows}
    by_title: dict[str, int] = {}
    for r in rows:
        by_title.setdefault(normalize_title(r["title"]), r["id"])

    key_to_id: dict[str, int] = {}
    created: list[int] = []
    rejected: list[dict] = []

    def resolve(key: str) -> int | None:
        if key in key_to_id:
            return key_to_id[key]
        m = EXISTING_KEY.fullmatch(key)
        return int(m[1]) if m and int(m[1]) in existing else None

    with conn:
        for n in proposal.nodes:
            m = EXISTING_KEY.fullmatch(n.key)
            if m:
                if int(m[1]) in existing:
                    key_to_id[n.key] = int(m[1])
                else:
                    rejected.append({"node": n.key, "prereq": None, "reason": f"no existing node {n.key}"})
                continue
            title_key = normalize_title(n.title)
            if title_key not in by_title:
                by_title[title_key] = _insert_node(conn, n.title, n.summary, n.learning_goals, "suggested")
                created.append(by_title[title_key])
            key_to_id[n.key] = by_title[title_key]
        focus_id = resolve(proposal.focus_key)
        if focus_id is None:
            raise ValueError(f"focus_key {proposal.focus_key!r} is not a proposed key or an existing node")
        for n in proposal.nodes:
            if n.key not in key_to_id:
                continue
            for prereq in n.prereq_keys:
                src = resolve(prereq)
                if src is None:
                    rejected.append({"node": n.key, "prereq": prereq, "reason": "unknown key"})
                    continue
                try:
                    _insert_edge(conn, src, key_to_id[n.key])
                except CycleError:
                    rejected.append({"node": n.key, "prereq": prereq, "reason": "would create a cycle"})
    return {"focus_id": focus_id, "created": created, "key_to_id": key_to_id, "rejected": rejected}


def lesson_context(conn: sqlite3.Connection, node_id: int) -> dict:
    node = get_node(conn, node_id)
    states = node_states(conn)
    rows = {r["id"]: r for r in conn.execute("SELECT id, title, summary FROM nodes")}
    return {
        "node": {
            "id": node["id"],
            "title": node["title"],
            "summary": node["summary"],
            "learning_goals": json.loads(node["learning_goals"]),
        },
        "ancestors": [
            {"id": a, "title": rows[a]["title"], "summary": rows[a]["summary"], "state": states[a], "depth": depth}
            for a, depth in ancestors(conn, node_id)
        ],
        "dependents": [
            {"id": r["id"], "title": r["title"]}
            for r in conn.execute(
                "SELECT n.id, n.title FROM edges e JOIN nodes n ON n.id = e.dst WHERE e.src = ? ORDER BY n.id",
                (node_id,),
            )
        ],
    }


def create_lesson(conn: sqlite3.Connection, lesson_id: str, node_id: int) -> None:
    """Insert a queued lesson; write data/lessons/<lesson_id>/context.json first so every lessons row has one."""
    now = time.time()
    with conn:
        conn.execute(
            "INSERT INTO lessons (id, node_id, status, created_at, updated_at) VALUES (?, ?, 'queued', ?, ?)",
            (lesson_id, node_id, now, now),
        )


def get_lesson(conn: sqlite3.Connection, lesson_id: str) -> dict:
    row = conn.execute("SELECT * FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    if row is None:
        raise NotFound(f"lesson {lesson_id} not found")
    return dict(row)


def latest_lesson(conn: sqlite3.Connection, node_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM lessons WHERE node_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1", (node_id,)
    ).fetchone()
    return dict(row) if row else None


def set_lesson_status(conn: sqlite3.Connection, lesson_id: str, status: str, error: str | None = None) -> None:
    with conn:
        conn.execute(
            "UPDATE lessons SET status = ?, error = ?, updated_at = ? WHERE id = ?",
            (status, error, time.time(), lesson_id),
        )


def set_lesson_stage(conn: sqlite3.Connection, lesson_id: str, stage: str) -> None:
    with conn:
        conn.execute("UPDATE lessons SET stage = ?, updated_at = ? WHERE id = ?", (stage, time.time(), lesson_id))


def fail_interrupted_lessons(conn: sqlite3.Connection) -> list[str]:
    """Mark lessons left queued/running by a previous process as failed, so they can be resumed."""
    ids = [r["id"] for r in conn.execute("SELECT id FROM lessons WHERE status IN (?, ?)", ACTIVE_LESSON)]
    for lesson_id in ids:
        set_lesson_status(conn, lesson_id, "failed", "interrupted: edu stopped before the lesson finished")
    return ids


def record_event(
    conn: sqlite3.Connection, type: str, *, node_id: int, lesson_id: str | None, payload: dict
) -> bool:
    """Append an event; returns False when it was a repeat checkpoint_answered (only first attempts are kept)."""
    with conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO events (ts, type, node_id, lesson_id, payload) VALUES (?, ?, ?, ?, ?)",
            (time.time(), type, node_id, lesson_id, json.dumps(payload)),
        )
    return cur.rowcount == 1


def check_accuracy(conn: sqlite3.Connection, lesson_id: str, check_ids: list[str]) -> float | None:
    """First-attempt accuracy over the lesson's `check` checkpoints; unanswered ones count as wrong."""
    if not check_ids:
        return None
    correct = set()
    for r in conn.execute(
        "SELECT payload FROM events WHERE type = 'checkpoint_answered' AND lesson_id = ?", (lesson_id,)
    ):
        payload = json.loads(r["payload"])
        if payload["correct"]:
            correct.add(payload["cid"])
    return sum(cid in correct for cid in check_ids) / len(check_ids)


def gate_passes(mcq_accuracy: float | None, grade_passed: bool) -> bool:
    return grade_passed and (mcq_accuracy is None or mcq_accuracy >= GATE_MCQ_ACCURACY)


def final_graded(conn: sqlite3.Connection, lesson_id: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM events WHERE lesson_id = ? AND type = 'final_graded' LIMIT 1", (lesson_id,)
    ).fetchone() is not None


def gate_failed(conn: sqlite3.Connection, lesson_id: str) -> bool:
    """Whether the lesson's final answer was graded but the lesson has not passed the gate."""
    types = {
        r["type"]
        for r in conn.execute(
            "SELECT DISTINCT type FROM events WHERE lesson_id = ? AND type IN ('final_graded', 'lesson_passed')",
            (lesson_id,),
        )
    }
    return types == {"final_graded"}


def _insert_node(
    conn: sqlite3.Connection, title: str, summary: str, learning_goals: Iterable[str], origin: str
) -> int:
    cur = conn.execute(
        "INSERT INTO nodes (title, summary, learning_goals, origin, created_at) VALUES (?, ?, ?, ?, ?)",
        (title.strip(), summary.strip(), json.dumps(list(learning_goals)), origin, time.time()),
    )
    return cur.lastrowid


def _insert_edge(conn: sqlite3.Connection, src: int, dst: int) -> None:
    closes_cycle = conn.execute(
        """
        WITH RECURSIVE down(id) AS (
            SELECT :dst UNION SELECT e.dst FROM edges e JOIN down ON e.src = down.id
        )
        SELECT 1 FROM down WHERE id = :src LIMIT 1
        """,
        {"src": src, "dst": dst},
    ).fetchone()
    if closes_cycle:
        raise CycleError(f"edge {src} -> {dst} would create a cycle")
    conn.execute("INSERT OR IGNORE INTO edges (src, dst) VALUES (?, ?)", (src, dst))
    conn.execute("UPDATE nodes SET primary_parent_id = ? WHERE id = ? AND primary_parent_id IS NULL", (src, dst))


def _repair_primary(conn: sqlite3.Connection, node_id: int) -> None:
    conn.execute(
        """
        UPDATE nodes SET primary_parent_id = (SELECT src FROM edges WHERE dst = :n ORDER BY id LIMIT 1)
        WHERE id = :n AND (primary_parent_id IS NULL
                           OR primary_parent_id NOT IN (SELECT src FROM edges WHERE dst = :n))
        """,
        {"n": node_id},
    )
