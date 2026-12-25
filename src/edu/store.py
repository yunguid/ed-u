"""The v2 library store over edu.db: a containment forest of nodes, soft links, placements, lessons, the practice
ladder (sets, items, attempts, gate results, reveals) and tutor Q&A. Functions take a connection from
edu.db.connect() and, for anything that belongs to a learner, `user_id`.

Contracts other modules rely on:

- The library is a forest: parent_id NULL = top-level subject. depth, stage and rollups are derived on read.
- Stage per (user, node), an index into STAGES: new; started (the node has a lesson or practice set); learned (a
  basics set passed); practiced (an advanced set passed); mastered (an assignment set passed).
- rollup of a node = counts over its subtree including itself: total, and how many nodes are at >= each stage.
- Links: builds_on means src builds on dst; related is stored once with src_id < dst_id. A link may not join a
  node to its own ancestor or descendant, may not duplicate a pair, and builds_on links stay acyclic.
- Positions are insert-only (place_positions). A move (patch_node parent_id, apply_ops move, undo of a move)
  clears the moved subtree's x, y in the same transaction, so the client re-places it.
- apply_ops runs a placement's ops in one transaction: a bad create or move aborts it all; a bad link is skipped
  and reported in "rejected". undo_placement moves adopted nodes back (parent and sibling ord) before deleting
  created ones, so an undone umbrella never cascades into the subjects it adopted; it refuses (Conflict) once later
  work hangs off a node it would delete.
- A lesson's kind (overview when its node has children, else concept) and tier (difficulty 1-2 basics,
  3 intermediate, 4 advanced) are fixed at creation; lesson_context (context.json) carries the same values.
- import_lesson_set turns a finished lesson's checkpoints and final question into its basics set and marks the
  lesson ready, in one transaction. Items: c1.. (prediction | mcq, answer key in the order the manifest SHOWS
  the options) and 'final' (written, answer key = the plan's FinalQuestion).
- Basics gate (v1's lesson gate), decided once after the first graded final: first-attempt accuracy over the mcq
  items >= GATE_MCQ_ACCURACY (unanswered = wrong; no mcq items = gated by the final alone) and that final passed.
- Apply/Project gate: the first graded, passing attempt that is not assisted passes the set. An attempt is
  assisted when a solution reveal for its item existed when it was submitted (start_attempt). Failing attempts
  write no set result.
"""

import json
import sqlite3
import time
from collections import defaultdict

STAGES = ("new", "started", "learned", "practiced", "mastered")
ROLLUP_KEYS = ("total", *STAGES[1:])
RUNG_STAGE = {"basics": 2, "advanced": 3, "assignment": 4}
TIER_BY_DIFFICULTY = {1: "basics", 2: "basics", 3: "intermediate", 4: "advanced"}
ACTIVE_LESSON = ("queued", "running")
GATE_MCQ_ACCURACY = 0.75
NODE_COLUMNS = "id, parent_id, ord, title, summary, difficulty, expandable, x, y, hue"
NODE_COLUMN_NAMES = tuple(c.strip() for c in NODE_COLUMNS.split(","))


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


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


def _lesson_refs(conn: sqlite3.Connection, user_id: int, node_id: int | None = None) -> dict[int, dict]:
    """The latest lesson of each node (or of one node) as {id, kind, tier, status, stage, error, gate_failed};
    gate_failed: its basics set was decided and did not pass, so starting the lesson again makes a retake."""
    latest: dict[int, dict] = {}
    for r in conn.execute(
        "SELECT l.id, l.node_id, l.kind, l.tier, l.status, l.stage, l.error, sr.passed AS gate"
        " FROM lessons l JOIN nodes n ON n.id = l.node_id AND n.user_id = :u"
        " LEFT JOIN practice_sets ps ON ps.lesson_id = l.id"
        " LEFT JOIN set_results sr ON sr.set_id = ps.id AND sr.user_id = :u"
        + ("" if node_id is None else " WHERE l.node_id = :n")
        + " ORDER BY l.created_at, l.rowid",
        {"u": user_id, "n": node_id},
    ):
        latest[r["node_id"]] = {
            "id": r["id"], "kind": r["kind"], "tier": r["tier"], "status": r["status"], "stage": r["stage"],
            "error": r["error"], "gate_failed": r["gate"] == 0,
        }
    return latest


def snapshot(conn: sqlite3.Connection, user_id: int) -> dict:
    """GET /api/graph: every node with depth, stage, latest lesson and rollup, plus every link."""
    rows = conn.execute(
        f"SELECT {NODE_COLUMNS} FROM nodes WHERE user_id = ? ORDER BY parent_id, ord, id", (user_id,)
    ).fetchall()
    stage = stages(conn, user_id)
    depth, counts = rollups({r["id"]: r["parent_id"] for r in rows}, stage)
    latest = _lesson_refs(conn, user_id)
    nodes = [
        {
            **dict(r),
            "expandable": bool(r["expandable"]),
            "depth": depth[r["id"]],
            "stage": STAGES[stage.get(r["id"], 0)],
            "lesson": latest.get(r["id"]),
            "rollup": dict(zip(ROLLUP_KEYS, counts[r["id"]])),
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


def _build_node_view(
    conn: sqlite3.Connection, user_id: int, row: sqlite3.Row, stage: dict[int, int], ancestors: list[int]
) -> dict:
    node_id = row["id"]
    under = [stage.get(i, 0) for i in subtree_ids(conn, node_id)]
    return {
        **{k: row[k] for k in NODE_COLUMN_NAMES},
        "expandable": bool(row["expandable"]),
        "depth": len(ancestors),
        "stage": STAGES[stage.get(node_id, 0)],
        "lesson": _lesson_refs(conn, user_id, node_id).get(node_id),
        "rollup": {"total": len(under), **{name: sum(s >= k for s in under) for k, name in enumerate(STAGES) if k}},
    }


def node_view(conn: sqlite3.Connection, user_id: int, node_id: int) -> dict:
    """One node exactly as it appears in snapshot(), without loading the library."""
    row = conn.execute(f"SELECT {NODE_COLUMNS} FROM nodes WHERE id = ? AND user_id = ?", (node_id, user_id)).fetchone()
    if row is None:
        raise NotFound(f"node {node_id} not found")
    return _build_node_view(conn, user_id, row, stages(conn, user_id), ancestor_ids(conn, node_id))


def node_detail(conn: sqlite3.Connection, user_id: int, node_id: int) -> dict:
    """GET /api/nodes/{id}: node_view plus learner_context, path (root first), children (in order), links with
    both titles, all lessons (newest first), practice sets (newest first) with this user's result, and the
    placement that created the node."""
    node = _node(conn, user_id, node_id)
    stage = stages(conn, user_id)
    ancestors = ancestor_ids(conn, node_id)
    view = _build_node_view(conn, user_id, node, stage, ancestors)
    up = ancestors[::-1]
    titles = (
        {r["id"]: r["title"] for r in conn.execute(
            f"SELECT id, title FROM nodes WHERE id IN ({','.join('?' * len(up))})", up)}
        if up else {}
    )
    children = [
        {"id": r["id"], "title": r["title"], "stage": STAGES[stage.get(r["id"], 0)], "summary": r["summary"]}
        for r in conn.execute(
            "SELECT id, title, summary FROM nodes WHERE user_id = ? AND parent_id = ? ORDER BY ord, id",
            (user_id, node_id),
        )
    ]
    links = [
        dict(r)
        for r in conn.execute(
            "SELECT l.id, l.src_id, l.dst_id, l.kind, l.why, s.title AS src_title, d.title AS dst_title FROM links l"
            " JOIN nodes s ON s.id = l.src_id JOIN nodes d ON d.id = l.dst_id"
            " WHERE l.src_id = :n OR l.dst_id = :n ORDER BY l.id",
            {"n": node_id},
        )
    ]
    lessons = [
        dict(r)
        for r in conn.execute(
            "SELECT id, kind, tier, status, stage, error, created_at FROM lessons WHERE node_id = ?"
            " ORDER BY created_at DESC, rowid DESC",
            (node_id,),
        )
    ]
    sets = [
        {
            "id": r["id"], "rung": r["rung"], "lesson_id": r["lesson_id"], "created_at": r["created_at"],
            "result": None if r["passed"] is None else
            {"passed": bool(r["passed"]), "detail": json.loads(r["detail"]), "decided_at": r["decided_at"]},
        }
        for r in conn.execute(
            "SELECT ps.id, ps.rung, ps.lesson_id, ps.created_at, sr.passed, sr.detail, sr.decided_at"
            " FROM practice_sets ps LEFT JOIN set_results sr ON sr.set_id = ps.id AND sr.user_id = ?"
            " WHERE ps.node_id = ? ORDER BY ps.created_at DESC, ps.rowid DESC",
            (user_id, node_id),
        )
    ]
    placement = (
        None if node["placement_id"] is None
        else conn.execute(
            "SELECT id, text FROM placements WHERE id = ? AND user_id = ?", (node["placement_id"], user_id)
        ).fetchone()
    )
    return {
        **view,
        "learner_context": node["learner_context"],
        "path": [{"id": a, "title": titles[a]} for a in up],
        "children": children,
        "links": links,
        "lessons": lessons,
        "practice_sets": sets,
        "placement": dict(placement) if placement else None,
    }


def _kind_and_tier(conn: sqlite3.Connection, node: sqlite3.Row) -> tuple[str, str]:
    has_children = conn.execute(
        "SELECT 1 FROM nodes WHERE user_id = ? AND parent_id = ? LIMIT 1", (node["user_id"], node["id"])
    ).fetchone()
    return ("overview" if has_children else "concept"), TIER_BY_DIFFICULTY[node["difficulty"]]


def lesson_context(conn: sqlite3.Connection, user_id: int, node_id: int) -> dict:
    """context.json for the lesson planner: where the node sits, what it builds on, what the learner knows and
    said. learner_context is nearest first; request is the text of the nearest placement on the path from the
    node up whose text is not empty (the learner's words that created this branch), or None."""
    node = _node(conn, user_id, node_id)
    kind, tier = _kind_and_tier(conn, node)
    rows = {r["id"]: r for r in conn.execute(
        "SELECT id, parent_id, title, summary, learner_context, placement_id FROM nodes WHERE user_id = ?"
        " ORDER BY parent_id, ord, id", (user_id,))}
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
    nearest_first = [node_id, *reversed(up)]
    placement_ids = [rows[i]["placement_id"] for i in nearest_first if rows[i]["placement_id"] is not None]
    texts = {r["id"]: r["text"] for r in conn.execute(
        f"SELECT id, text FROM placements WHERE user_id = ? AND id IN ({','.join('?' * len(placement_ids))})",
        (user_id, *placement_ids))}
    links = conn.execute("SELECT * FROM links WHERE src_id = :n OR dst_id = :n ORDER BY id", {"n": node_id}).fetchall()
    return {
        "node": {k: node[k] for k in ("id", "title", "summary", "difficulty")},
        "lesson_kind": kind,
        "tier": tier,
        "path": [{"id": a, "title": rows[a]["title"], "summary": rows[a]["summary"]} for a in up],
        "learner_context": [rows[i]["learner_context"] for i in nearest_first if rows[i]["learner_context"]],
        "request": next((texts[p] for p in placement_ids if texts[p]), None),
        "children": [brief(r["id"], summary=r["summary"]) for r in rows.values() if r["parent_id"] == node_id],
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


def create_node(conn: sqlite3.Connection, user_id: int, title: str, parent_id: int | None = None,
                summary: str = "", difficulty: int = 2) -> int:
    """A node made by hand (no placement). NotFound for an unknown parent."""
    if parent_id is not None:
        _node(conn, user_id, parent_id)
    with conn:
        return _insert_node(conn, user_id, parent_id, title, summary, difficulty)


def patch_node(conn: sqlite3.Connection, user_id: int, node_id: int, changes: dict) -> None:
    """Apply the given fields (parent_id, ord, title, summary, learner_context, expandable). A new parent_id is a
    move: Conflict into the node's own subtree; the moved subtree's positions are cleared."""
    node = _node(conn, user_id, node_id)
    with conn:
        if "parent_id" in changes and changes["parent_id"] != node["parent_id"]:
            _move(conn, user_id, node_id, changes["parent_id"], changes.get("ord"))
        elif "ord" in changes:
            conn.execute("UPDATE nodes SET ord = ? WHERE id = ?", (changes["ord"], node_id))
        for column in ("title", "summary", "learner_context"):
            if column in changes:
                conn.execute(f"UPDATE nodes SET {column} = ? WHERE id = ?", (changes[column].strip(), node_id))
        if "expandable" in changes:
            conn.execute("UPDATE nodes SET expandable = ? WHERE id = ?", (int(changes["expandable"]), node_id))


def _move(conn, user_id, node_id, new_parent_id, ord=None) -> tuple[int | None, int]:
    """Re-parent a node (and so its whole subtree), prune any links that now connect the moved subtree with a new
    ancestor, and clear the subtree's positions; returns the old parent and ord."""
    old = _node(conn, user_id, node_id)
    new_ancestors: list[int] = []
    if new_parent_id is not None:
        _node(conn, user_id, new_parent_id)
        parent_ancestors = ancestor_ids(conn, new_parent_id)
        if new_parent_id == node_id or node_id in parent_ancestors:
            raise Conflict(f"cannot move node {node_id} into its own subtree")
        new_ancestors = [new_parent_id, *parent_ancestors]
    if ord is None:
        ord = conn.execute(
            "SELECT COALESCE(MAX(ord) + 1, 0) FROM nodes WHERE user_id = ? AND parent_id IS ?", (user_id, new_parent_id)
        ).fetchone()[0]
    conn.execute("UPDATE nodes SET parent_id = ?, ord = ? WHERE id = ?", (new_parent_id, ord, node_id))
    sub = subtree_ids(conn, node_id)
    if new_ancestors:
        sub_marks = ",".join("?" * len(sub))
        anc_marks = ",".join("?" * len(new_ancestors))
        conn.execute(
            f"DELETE FROM links WHERE (src_id IN ({sub_marks}) AND dst_id IN ({anc_marks}))"
            f" OR (dst_id IN ({sub_marks}) AND src_id IN ({anc_marks}))",
            (*sub, *new_ancestors, *sub, *new_ancestors),
        )
    conn.executemany("UPDATE nodes SET x = NULL, y = NULL WHERE id = ?", [(i,) for i in sub])
    return old["parent_id"], old["ord"]


def _clear_positions(conn, node_id) -> None:
    """A moved subtree is re-placed by the client under its new parent (galaxy insert); its old spot stays empty."""
    conn.executemany("UPDATE nodes SET x = NULL, y = NULL WHERE id = ?", [(i,) for i in subtree_ids(conn, node_id)])


def delete_subtree(conn: sqlite3.Connection, user_id: int, node_id: int) -> dict:
    """Delete a node and everything under it (cascade). Conflict while a lesson in the subtree is queued/running."""
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        _node(conn, user_id, node_id)
        ids = subtree_ids(conn, node_id)
        marks = ",".join("?" * len(ids))
        busy = conn.execute(
            f"SELECT id FROM lessons WHERE node_id IN ({marks}) AND status IN (?, ?) LIMIT 1", (*ids, *ACTIVE_LESSON)
        ).fetchone()
        if busy:
            raise Conflict(f"lesson {busy[0]} in this subtree is being generated")
        conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
    return {"deleted": len(ids)}


def add_link(conn: sqlite3.Connection, user_id: int, src: int, dst: int, kind: str, why: str = "",
             placement_id: int | None = None) -> dict:
    """Returns the stored link {id, src_id, dst_id, kind, why} (a related link is stored with src_id < dst_id)."""
    with conn:
        link_id = _add_link(conn, user_id, src, dst, kind, why, placement_id)
    return dict(conn.execute("SELECT id, src_id, dst_id, kind, why FROM links WHERE id = ?", (link_id,)).fetchone())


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


def delete_link(conn: sqlite3.Connection, user_id: int, link_id: int) -> None:
    owned = conn.execute(
        "SELECT 1 FROM links l JOIN nodes n ON n.id = l.src_id AND n.user_id = ? WHERE l.id = ?", (user_id, link_id)
    ).fetchone()
    if owned is None:
        raise NotFound(f"link {link_id} not found")
    with conn:
        conn.execute("DELETE FROM links WHERE id = ?", (link_id,))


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


# ---------------------------------------------------------------- writes: placements


def start_placement(conn: sqlite3.Connection, user_id: int, kind: str, text: str, anchor_id: int | None = None) -> int:
    now = time.time()
    with conn:
        return conn.execute(
            "INSERT INTO placements (user_id, kind, text, anchor_id, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'locating', ?, ?)",
            (user_id, kind, text, anchor_id, now, now),
        ).lastrowid


def set_placement_status(conn: sqlite3.Connection, user_id: int, placement_id: int, status: str, *,
                         error: str | None = None, decision: dict | None = None) -> None:
    """Set status and error; `decision` replaces the stored decision when given."""
    with conn:
        cur = conn.execute(
            "UPDATE placements SET status = ?, error = ?, decision = COALESCE(?, decision), updated_at = ?"
            " WHERE id = ? AND user_id = ?",
            (status, error, None if decision is None else json.dumps(decision), time.time(), placement_id, user_id),
        )
    if cur.rowcount == 0:
        raise NotFound(f"placement {placement_id} not found")


def list_placements(conn: sqlite3.Connection, user_id: int, limit: int = 20) -> list[dict]:
    """Newest first: [{id, kind, text, status, focus_id, error, decision, created_at, undoable}]; undoable is whether
    undo_placement would accept it now."""

    def undoable(row: sqlite3.Row) -> bool:
        try:
            _undo_ops(conn, row)
        except Conflict:
            return False
        return True

    return [
        {**{k: r[k] for k in ("id", "kind", "text", "status", "focus_id", "error", "created_at")},
         "decision": None if r["decision"] is None else json.loads(r["decision"]), "undoable": undoable(r)}
        for r in conn.execute("SELECT * FROM placements WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit))
    ]


def apply_ops(conn: sqlite3.Connection, user_id: int, placement_id: int, ops: list[dict], *,
              decision: dict | None = None, focus: int | str | None = None) -> dict:
    """Ops: {"op":"create","key","parent","title","summary","difficulty","learner_context","ord"?} (parent: node
    id, a key created earlier in the list, or None), {"op":"move","id","to"}, {"op":"link","src","dst","kind",
    "why"} (src/dst: id or key). Sets the placement 'applied' with the ops as applied (ids resolved; a move is stored
    as {"op":"move","id","from","from_ord","to"}); `decision` replaces the stored decision when given.
    Returns {"key_to_id", "created", "moved", "links", "rejected", "focus_id"}."""
    if conn.execute("SELECT 1 FROM placements WHERE id = ? AND user_id = ?", (placement_id, user_id)).fetchone() is None:
        raise NotFound(f"placement {placement_id} not found")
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
                old, old_ord = _move(conn, user_id, op["id"], to)
                moved.append(op["id"])
                applied.append({"op": "move", "id": op["id"], "from": old, "from_ord": old_ord, "to": to})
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
            "UPDATE placements SET status = 'applied', ops = ?, decision = COALESCE(?, decision), focus_id = ?,"
            " updated_at = ? WHERE id = ?",
            (json.dumps(applied), None if decision is None else json.dumps(decision), focus_id, time.time(),
             placement_id),
        )
    return {"key_to_id": key_to_id, "created": created, "moved": moved, "links": links, "rejected": rejected,
            "focus_id": focus_id}


def undo_placement(conn: sqlite3.Connection, user_id: int, placement_id: int) -> None:
    """Reverse an applied placement. Conflict when later work depends on it: a created node has a lesson or practice
    set in its subtree, another placement or the learner put nodes under it, or a moved node was moved again."""
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM placements WHERE id = ? AND user_id = ?", (placement_id, user_id)).fetchone()
        if row is None:
            raise NotFound(f"placement {placement_id} not found")
        created, moves = _undo_ops(conn, row)
        for o in reversed(moves):
            conn.execute("UPDATE nodes SET parent_id = ?, ord = ? WHERE id = ?", (o["from"], o["from_ord"], o["id"]))
            _clear_positions(conn, o["id"])
        conn.execute("DELETE FROM links WHERE placement_id = ?", (placement_id,))
        conn.executemany("DELETE FROM nodes WHERE id = ?", [(n,) for n in reversed(created)])
        conn.execute("UPDATE placements SET status = 'undone', updated_at = ? WHERE id = ?", (time.time(), placement_id))


def _undo_ops(conn: sqlite3.Connection, row: sqlite3.Row) -> tuple[list[int], list[dict]]:
    """The created node ids and stored moves that undoing placement `row` reverses; Conflict when it is not applied
    or later work depends on it (see undo_placement)."""
    placement_id = row["id"]
    if row["status"] != "applied":
        raise Conflict(f"placement {placement_id} is {row['status']}")
    ops = json.loads(row["ops"])
    created = [o["id"] for o in ops if o["op"] == "create"]
    moves = [o for o in ops if o["op"] == "move"]
    move_ids = {o["id"] for o in moves}
    if moves:
        check_ids = list(move_ids | {o["from"] for o in moves if o["from"] is not None})
        marks = ",".join("?" * len(check_ids))
        parents = {
            r["id"]: r["parent_id"]
            for r in conn.execute(f"SELECT id, parent_id FROM nodes WHERE id IN ({marks})", check_ids)
        }
        for o in moves:
            if o["id"] not in parents or parents[o["id"]] != o["to"]:
                raise Conflict(f"node {o['id']} was moved or deleted since placement {placement_id}")
            if o["from"] is not None:
                if o["from"] not in parents:
                    raise Conflict(f"original parent {o['from']} of node {o['id']} was deleted since placement {placement_id}")
                if o["from"] == o["id"] or o["id"] in ancestor_ids(conn, o["from"]):
                    raise Conflict(f"original parent {o['from']} of node {o['id']} moved inside its subtree")
    still_there = {r[0] for r in conn.execute("SELECT id FROM nodes WHERE placement_id = ?", (placement_id,))}
    alive_created = [nid for nid in created if nid in still_there and nid not in move_ids]
    if alive_created:
        # Traverse every created node's subtree once, stopping at other created nodes (which have their own seed)
        # and at moved subtrees (which return where they came from).
        stop_ids = list(set(alive_created) | move_ids)
        alive_marks = ",".join("?" * len(alive_created))
        stop_marks = ",".join("?" * len(stop_ids))
        created_marks = ",".join("?" * len(created))
        added = conn.execute(
            f"WITH RECURSIVE sub(root_id, id) AS ("
            f"  SELECT id, id FROM nodes WHERE id IN ({alive_marks})"
            f"  UNION ALL"
            f"  SELECT sub.root_id, n.id FROM nodes n JOIN sub ON n.parent_id = sub.id"
            f"  WHERE n.id NOT IN ({stop_marks})"
            f") SELECT root_id, id FROM sub WHERE id NOT IN ({created_marks}) LIMIT 1",
            (*alive_created, *stop_ids, *created),
        ).fetchone()
        if added is not None:
            raise Conflict(f"node {added['id']} was added under node {added['root_id']} after placement {placement_id}")
        busy = conn.execute(
            f"SELECT node_id FROM lessons WHERE node_id IN ({alive_marks})"
            f" UNION ALL SELECT node_id FROM practice_sets WHERE node_id IN ({alive_marks}) LIMIT 1",
            (*alive_created, *alive_created),
        ).fetchone()
        if busy is not None:
            raise Conflict(f"node {busy[0]} has lessons or practice; delete it explicitly instead")
    return created, moves


# ---------------------------------------------------------------- lessons


def create_lesson(conn: sqlite3.Connection, user_id: int, lesson_id: str, node_id: int) -> dict:
    """Insert a queued lesson whose kind and tier come from the node now (see lesson_context); returns
    {id, kind, tier}. Write data/lessons/<lesson_id>/context.json first, so every lessons row has one."""
    kind, tier = _kind_and_tier(conn, _node(conn, user_id, node_id))
    now = time.time()
    with conn:
        conn.execute(
            "INSERT INTO lessons (id, node_id, kind, tier, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'queued', ?, ?)",
            (lesson_id, node_id, kind, tier, now, now),
        )
    return {"id": lesson_id, "kind": kind, "tier": tier}


def get_lesson(conn: sqlite3.Connection, user_id: int, lesson_id: str) -> dict:
    """The lessons row plus set_id, its basics set (None until the lesson is ready)."""
    row = conn.execute(
        "SELECT l.*, ps.id AS set_id FROM lessons l JOIN nodes n ON n.id = l.node_id AND n.user_id = ?"
        " LEFT JOIN practice_sets ps ON ps.lesson_id = l.id WHERE l.id = ?",
        (user_id, lesson_id),
    ).fetchone()
    if row is None:
        raise NotFound(f"lesson {lesson_id} not found")
    return dict(row)


def latest_lesson(conn: sqlite3.Connection, user_id: int, node_id: int) -> dict | None:
    """The node's latest lesson as in snapshot() (with gate_failed); NotFound for an unknown node."""
    _node(conn, user_id, node_id)
    return _lesson_refs(conn, user_id, node_id).get(node_id)


def list_active_lessons(conn: sqlite3.Connection, user_id: int) -> list[dict]:
    """Lessons being generated, running first, then queued in the order they were queued:
    [{id, node_id, title, status, stage}]; stage is None while queued (a resumed lesson keeps its last run's)."""
    return [
        {**dict(r), "stage": r["stage"] if r["status"] == "running" else None}
        for r in conn.execute(
            "SELECT l.id, l.node_id, n.title, l.status, l.stage FROM lessons l"
            " JOIN nodes n ON n.id = l.node_id AND n.user_id = ? WHERE l.status IN (?, ?)"
            " ORDER BY l.status = 'running' DESC, l.updated_at",
            (user_id, *ACTIVE_LESSON),
        )
    ]


def set_lesson_status(conn: sqlite3.Connection, lesson_id: str, status: str, error: str | None = None) -> None:
    with conn:
        conn.execute(
            "UPDATE lessons SET status = ?, error = ?, updated_at = ? WHERE id = ?",
            (status, error, time.time(), lesson_id),
        )


def set_lesson_stage(conn: sqlite3.Connection, lesson_id: str, stage: str) -> None:
    with conn:
        conn.execute("UPDATE lessons SET stage = ?, updated_at = ? WHERE id = ?", (stage, time.time(), lesson_id))


def import_lesson_set(conn: sqlite3.Connection, user_id: int, lesson_id: str, set_id: str, manifest: dict,
                      answer_key: dict, final_question: dict) -> str:
    """When a lesson's files are complete: its checkpoints and final question become the node's basics set, and
    the lesson becomes ready, in one transaction."""
    node_id = get_lesson(conn, user_id, lesson_id)["node_id"]
    items = [
        (set_id, c["id"], i, "prediction" if c["kind"] == "prediction" else "mcq",
         json.dumps({k: c[k] for k in ("question", "options", "time", "rewatch_scene")}),
         json.dumps(answer_key[c["id"]]))
        for i, c in enumerate(manifest["checkpoints"])
    ]
    items.append((set_id, "final", len(items), "written", json.dumps({"question": final_question["question"]}),
                  json.dumps(final_question)))
    now = time.time()
    with conn:
        conn.execute(
            "INSERT INTO practice_sets (id, node_id, rung, lesson_id, created_at) VALUES (?, ?, 'basics', ?, ?)",
            (set_id, node_id, lesson_id, now),
        )
        conn.executemany(
            "INSERT INTO practice_items (set_id, local_id, ord, kind, prompt, answer_key) VALUES (?, ?, ?, ?, ?, ?)",
            items,
        )
        conn.execute("UPDATE lessons SET status = 'ready', error = NULL, updated_at = ? WHERE id = ?", (now, lesson_id))
    return set_id


def import_assignment_set(conn: sqlite3.Connection, user_id: int, node_id: int, set_id: str, rung: str, spec: dict,
                          learner_view: dict) -> str:
    """An Apply (rung 'advanced') or Project (rung 'assignment') task: one item 'task' whose prompt is the
    learner's view of the spec and whose answer key is the full spec."""
    _node(conn, user_id, node_id)
    now = time.time()
    with conn:
        conn.execute(
            "INSERT INTO practice_sets (id, node_id, rung, lesson_id, created_at) VALUES (?, ?, ?, NULL, ?)",
            (set_id, node_id, rung, now),
        )
        conn.execute(
            "INSERT INTO practice_items (set_id, local_id, ord, kind, prompt, answer_key)"
            " VALUES (?, 'task', 0, 'assignment', ?, ?)",
            (set_id, json.dumps(learner_view), json.dumps(spec)),
        )
    return set_id


def lesson_item(conn: sqlite3.Connection, user_id: int, lesson_id: str, local_id: str) -> sqlite3.Row:
    """An item of the lesson's basics set by its local id (c1.., 'final')."""
    row = conn.execute(
        "SELECT i.* FROM practice_items i JOIN practice_sets ps ON ps.id = i.set_id"
        " JOIN nodes n ON n.id = ps.node_id AND n.user_id = ? WHERE ps.lesson_id = ? AND i.local_id = ?",
        (user_id, lesson_id, local_id),
    ).fetchone()
    if row is None:
        raise NotFound(f"item {local_id} not found in lesson {lesson_id}")
    return row


# ---------------------------------------------------------------- attempts and gates


def _item(conn: sqlite3.Connection, user_id: int, item_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT i.*, ps.rung FROM practice_items i JOIN practice_sets ps ON ps.id = i.set_id"
        " JOIN nodes n ON n.id = ps.node_id AND n.user_id = ? WHERE i.id = ?",
        (user_id, item_id),
    ).fetchone()
    if row is None:
        raise NotFound(f"item {item_id} not found")
    return row


def _first_graded(conn: sqlite3.Connection, user_id: int, item_id: int) -> int | None:
    return conn.execute(
        "SELECT MIN(id) FROM attempts WHERE item_id = ? AND user_id = ? AND status = 'graded'", (item_id, user_id)
    ).fetchone()[0]


def record_graded_attempt(conn: sqlite3.Connection, user_id: int, item_id: int, answer: dict, score: float,
                          passed: bool, grade: dict, meta: dict | None = None) -> tuple[int, bool]:
    """An instantly graded attempt (a checkpoint); returns (attempt_id, first) where first = no earlier graded one."""
    _item(conn, user_id, item_id)
    now = time.time()
    with conn:
        first = _first_graded(conn, user_id, item_id) is None
        aid = conn.execute(
            "INSERT INTO attempts (user_id, item_id, answer, meta, status, score, passed, grade, created_at, graded_at)"
            " VALUES (?, ?, ?, ?, 'graded', ?, ?, ?, ?, ?)",
            (user_id, item_id, json.dumps(answer), json.dumps(meta or {}), score, int(passed), json.dumps(grade),
             now, now),
        ).lastrowid
    return aid, first


def start_attempt(conn: sqlite3.Connection, user_id: int, item_id: int, answer: dict, meta: dict | None = None) -> int:
    """An attempt being graded; meta gets "assisted": whether a solution reveal already exists for the item."""
    _item(conn, user_id, item_id)
    assisted = conn.execute(
        "SELECT 1 FROM reveals WHERE item_id = ? AND user_id = ? AND what = 'solution'", (item_id, user_id)
    ).fetchone() is not None
    with conn:
        return conn.execute(
            "INSERT INTO attempts (user_id, item_id, answer, meta, status, created_at) VALUES (?, ?, ?, ?, 'grading', ?)",
            (user_id, item_id, json.dumps(answer), json.dumps({**(meta or {}), "assisted": assisted}), time.time()),
        ).lastrowid


def finish_attempt(conn: sqlite3.Connection, user_id: int, attempt_id: int, *, score: float | None = None,
                   passed: bool | None = None, grade: dict | None = None, error: str | None = None) -> bool:
    """Grade (score and passed) or fail (error) an attempt that is 'grading'. Returns whether it is now the
    item's earliest graded attempt (always False for a failed one)."""
    row = conn.execute("SELECT * FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user_id)).fetchone()
    if row is None:
        raise NotFound(f"attempt {attempt_id} not found")
    if row["status"] != "grading":
        raise Conflict(f"attempt {attempt_id} is already {row['status']}")
    grade_json = None if grade is None else json.dumps(grade)
    with conn:
        if error is None:
            conn.execute(
                "UPDATE attempts SET status = 'graded', score = ?, passed = ?, grade = ?, graded_at = ? WHERE id = ?",
                (score, int(passed), grade_json, time.time(), attempt_id),
            )
        else:
            conn.execute("UPDATE attempts SET status = 'failed', grade = ?, error = ? WHERE id = ?",
                         (grade_json, error, attempt_id))
    return error is None and _first_graded(conn, user_id, row["item_id"]) == attempt_id


def _set_result(conn: sqlite3.Connection, user_id: int, set_id: str) -> dict | None:
    r = conn.execute("SELECT passed, detail FROM set_results WHERE user_id = ? AND set_id = ?", (user_id, set_id)).fetchone()
    return None if r is None else {"passed": bool(r["passed"]), **json.loads(r["detail"])}


def decide_basics_gate(conn: sqlite3.Connection, user_id: int, set_id: str) -> dict:
    """v1's lesson gate on a basics set, decided once after its first graded final answer; later calls return the
    recorded decision {passed, mcq_accuracy, score, attempt_id} (score and attempt_id: that first final)."""
    firsts = conn.execute(
        "SELECT i.kind, i.local_id, a.id, a.passed, a.score FROM practice_items i LEFT JOIN attempts a ON a.id = ("
        "  SELECT MIN(id) FROM attempts WHERE item_id = i.id AND user_id = :u AND status = 'graded')"
        " WHERE i.set_id = :s",
        {"u": user_id, "s": set_id},
    ).fetchall()
    final = next((r for r in firsts if r["local_id"] == "final"), None)
    if final is None or final["id"] is None:
        raise Conflict(f"set {set_id} has no graded final answer to decide its gate")
    mcq = [bool(r["passed"]) for r in firsts if r["kind"] == "mcq"]  # unanswered: passed is NULL -> wrong
    accuracy = sum(mcq) / len(mcq) if mcq else None
    passed = bool(final["passed"]) and (accuracy is None or accuracy >= GATE_MCQ_ACCURACY)
    detail = {"mcq_accuracy": accuracy, "score": final["score"], "attempt_id": final["id"]}
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO set_results (user_id, set_id, passed, detail, decided_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, set_id, int(passed), json.dumps(detail), time.time()),
        )
    return _set_result(conn, user_id, set_id)


def decide_assignment_gate(conn: sqlite3.Connection, user_id: int, attempt_id: int) -> dict | None:
    """After an Apply/Project attempt is graded: a passing attempt that is not assisted passes its set, unless the
    set already passed. Returns the set's result {passed, score, attempt_id} or None while it has not passed."""
    a = conn.execute(
        "SELECT a.status, a.passed, a.score, a.meta, i.set_id, ps.rung FROM attempts a"
        " JOIN practice_items i ON i.id = a.item_id JOIN practice_sets ps ON ps.id = i.set_id"
        " WHERE a.id = ? AND a.user_id = ?",
        (attempt_id, user_id),
    ).fetchone()
    if a is None:
        raise NotFound(f"attempt {attempt_id} not found")
    if a["rung"] == "basics":
        raise Conflict(f"attempt {attempt_id} belongs to a basics set; use decide_basics_gate")
    if a["status"] == "graded" and a["passed"] and not json.loads(a["meta"]).get("assisted"):
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO set_results (user_id, set_id, passed, detail, decided_at) VALUES (?, ?, 1, ?, ?)",
                (user_id, a["set_id"], json.dumps({"score": a["score"], "attempt_id": attempt_id}), time.time()),
            )
    return _set_result(conn, user_id, a["set_id"])


def reveal(conn: sqlite3.Connection, user_id: int, item_id: int, what: str) -> dict:
    """Open the next hint ({n, hint}; NotFound when none are left) or the reference solution
    ({reference_solution}; Conflict before the learner's first graded attempt) of an assignment item."""
    if what not in ("hint", "solution"):
        raise Conflict(f"unknown reveal kind {what!r}")
    item = _item(conn, user_id, item_id)
    if item["kind"] != "assignment":
        raise Conflict(f"item {item_id} is not an assignment")
    spec = json.loads(item["answer_key"])
    if what == "hint":
        with conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            n = conn.execute(
                "SELECT COUNT(*) FROM reveals WHERE item_id = ? AND user_id = ? AND what = 'hint'", (item_id, user_id)
            ).fetchone()[0]
            if n >= len(spec["hints"]):
                raise NotFound(f"item {item_id} has no more hints")
            conn.execute("INSERT INTO reveals (user_id, item_id, what, n, created_at) VALUES (?, ?, 'hint', ?, ?)",
                         (user_id, item_id, n, time.time()))
        return {"n": n, "hint": spec["hints"][n]}
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if _first_graded(conn, user_id, item_id) is None:
            raise Conflict("the solution opens after your first graded attempt")
        conn.execute("INSERT OR IGNORE INTO reveals (user_id, item_id, what, n, created_at)"
                     " VALUES (?, ?, 'solution', 0, ?)", (user_id, item_id, time.time()))
    return {"reference_solution": spec["reference_solution"]}


# ---------------------------------------------------------------- tutor


def add_tutor_qa(conn: sqlite3.Connection, user_id: int, lesson_id: str, t: float, question: str, via: str,
                 answer: str, see_beat: str | None) -> int:
    get_lesson(conn, user_id, lesson_id)
    with conn:
        return conn.execute(
            "INSERT INTO tutor_qa (user_id, lesson_id, t, question, via, answer, see_beat, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, lesson_id, t, question, via, answer, see_beat, time.time()),
        ).lastrowid


def list_tutor_qa(conn: sqlite3.Connection, user_id: int, lesson_id: str) -> list[dict]:
    get_lesson(conn, user_id, lesson_id)
    return [dict(r) for r in conn.execute(
        "SELECT * FROM tutor_qa WHERE lesson_id = ? AND user_id = ? ORDER BY id", (lesson_id, user_id))]


# ---------------------------------------------------------------- startup


def fail_interrupted(conn: sqlite3.Connection) -> dict[str, list]:
    """At startup, for every user: work a previous process left in flight is marked failed, so it can be retried
    (lessons resume under the same id). awaiting_choice placements hold no job and are left as they are.
    Returns the ids: {"lessons", "placements", "attempts"}."""
    now = time.time()
    with conn:
        lessons = [r[0] for r in conn.execute(
            "UPDATE lessons SET status = 'failed', error = 'interrupted: edu stopped before the lesson finished',"
            " updated_at = ? WHERE status IN ('queued', 'running') RETURNING id", (now,))]
        placements = [r[0] for r in conn.execute(
            "UPDATE placements SET status = 'failed', error = 'interrupted: edu stopped during this placement',"
            " updated_at = ? WHERE status IN ('locating', 'generating') RETURNING id", (now,))]
        attempts = [r[0] for r in conn.execute(
            "UPDATE attempts SET status = 'failed', error = 'interrupted' WHERE status = 'grading' RETURNING id")]
    return {"lessons": lessons, "placements": placements, "attempts": attempts}
