"""Timings of the v2 store's key operations on the synthetic library (python bench.py lib2000.sqlite).

Reads run N times on one warm connection; writes run on a fresh copy of the database each time (copy not timed)
and include the commit. Reported: median and p95 in milliseconds.
"""

import gzip
import json
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

import model

U = model.LOCAL_USER
N = 50


def timed(fn, n=N):
    out = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t) * 1000)
    out.sort()
    return {"median_ms": round(statistics.median(out), 3), "p95_ms": round(out[int(0.95 * (len(out) - 1))], 3)}


def timed_write(src: Path, fn, n=20):
    """fn(conn) on a fresh copy each run; returns timings and the last result."""
    out, result = [], None
    tmp = Path(tempfile.mkdtemp())
    for i in range(n):
        dst = tmp / f"w{i}.sqlite"
        shutil.copyfile(src, dst)
        conn = model.connect(dst)
        t = time.perf_counter()
        result = fn(conn)
        out.append((time.perf_counter() - t) * 1000)
        conn.close()
    shutil.rmtree(tmp)
    out.sort()
    return {"median_ms": round(statistics.median(out), 3), "p95_ms": round(out[int(0.95 * (len(out) - 1))], 3)}, result


SQL_ROLLUP = """
WITH RECURSIVE
 st(node_id, s) AS (
   SELECT node_id, MAX(s) FROM (
     SELECT l.node_id, 1 AS s FROM lessons l
     UNION ALL SELECT ps.node_id, 1 FROM practice_sets ps
     UNION ALL SELECT ps.node_id, CASE ps.rung WHEN 'basics' THEN 2 WHEN 'advanced' THEN 3 ELSE 4 END
       FROM set_results r JOIN practice_sets ps ON ps.id = r.set_id WHERE r.user_id = :u AND r.passed = 1)
   GROUP BY node_id),
 anc(a, d) AS (SELECT id, id FROM nodes WHERE user_id = :u
               UNION ALL SELECT anc.a, n.id FROM anc JOIN nodes n ON n.user_id = :u AND n.parent_id = anc.d)
SELECT anc.a, COUNT(*), SUM(COALESCE(st.s, 0) >= 1), SUM(COALESCE(st.s, 0) >= 2), SUM(COALESCE(st.s, 0) >= 3),
       SUM(COALESCE(st.s, 0) >= 4)
FROM anc LEFT JOIN st ON st.node_id = anc.d GROUP BY anc.a
"""

CLOSURE = """
CREATE TABLE node_paths (anc INTEGER NOT NULL, dsc INTEGER NOT NULL, dist INTEGER NOT NULL, PRIMARY KEY (anc, dsc))
  WITHOUT ROWID;
CREATE INDEX node_paths_dsc ON node_paths(dsc);
WITH RECURSIVE c(anc, dsc, dist) AS (SELECT id, id, 0 FROM nodes
  UNION ALL SELECT c.anc, n.id, c.dist + 1 FROM c JOIN nodes n ON n.parent_id = c.dsc)
INSERT INTO node_paths SELECT * FROM c;
"""
CLOSURE_ROLLUP = SQL_ROLLUP.split(" anc(a, d)")[0].rstrip().rstrip(",") + """
SELECT p.anc, COUNT(*), SUM(COALESCE(st.s, 0) >= 1), SUM(COALESCE(st.s, 0) >= 2), SUM(COALESCE(st.s, 0) >= 3),
       SUM(COALESCE(st.s, 0) >= 4)
FROM node_paths p LEFT JOIN st ON st.node_id = p.dsc GROUP BY p.anc
"""
CLOSURE_MOVE = [
    # detach: drop paths from the node's old ancestors into its subtree
    "DELETE FROM node_paths WHERE dsc IN (SELECT dsc FROM node_paths WHERE anc = :n)"
    " AND anc NOT IN (SELECT dsc FROM node_paths WHERE anc = :n)",
    # attach: every ancestor of the new parent (incl. itself) reaches every node of the subtree
    "INSERT INTO node_paths SELECT sup.anc, sub.dsc, sup.dist + sub.dist + 1 FROM node_paths sup"
    " JOIN node_paths sub ON sub.anc = :n WHERE sup.dsc = :p",
    "UPDATE nodes SET parent_id = :p WHERE id = :n",
]


def main(src: Path) -> dict:
    res: dict = {}
    conn = model.connect(src)
    subjects = [r[0] for r in conn.execute("SELECT id FROM nodes WHERE parent_id IS NULL ORDER BY id")]
    subject_sizes = {s: len(model.subtree_ids(conn, s)) for s in subjects}
    big = max(subject_sizes, key=subject_sizes.get)
    deep = conn.execute(
        "SELECT n.id FROM nodes n JOIN links l ON l.src_id = n.id WHERE n.parent_id IN"
        " (SELECT id FROM nodes WHERE parent_id IN (SELECT id FROM nodes WHERE parent_id IN"
        " (SELECT id FROM nodes WHERE parent_id IS NULL))) LIMIT 1").fetchone()[0]
    area_of_other = conn.execute("SELECT id FROM nodes WHERE parent_id = ? ORDER BY ord LIMIT 1",
                                 (subjects[0] if big != subjects[0] else subjects[1],)).fetchone()[0]
    res["library"] = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("nodes", "links", "lessons", "practice_items", "attempts", "set_results")}
    res["library"]["max_depth"] = max(model.rollups(
        {r[0]: r[1] for r in conn.execute("SELECT id, parent_id FROM nodes")}, {})[0].values())
    res["library"]["subject_sizes"] = sorted(subject_sizes.values())

    # --- reads
    snap = model.snapshot(conn, U)
    body = json.dumps(snap, separators=(",", ":")).encode()
    res["snapshot"] = {**timed(lambda: model.snapshot(conn, U)),
                       "json_bytes": len(body), "gzip_bytes": len(gzip.compress(body)),
                       "json_dumps": timed(lambda: json.dumps(model.snapshot(conn, U), separators=(",", ":")), 20)}
    res["snapshot_parts"] = {
        "nodes_select": timed(lambda: conn.execute(
            "SELECT id, parent_id, ord, title, summary, difficulty, expandable, x, y, pinned FROM nodes"
            " WHERE user_id = ? ORDER BY parent_id, ord, id", (U,)).fetchall()),
        "stages": timed(lambda: model.stages(conn, U)),
    }
    parent = {r[0]: r[1] for r in conn.execute("SELECT id, parent_id FROM nodes")}
    stage = model.stages(conn, U)
    res["snapshot_parts"]["python_rollup"] = timed(lambda: model.rollups(parent, stage))
    py = model.rollups(parent, stage)[1]

    sql = {r[0]: list(r[1:]) for r in conn.execute(SQL_ROLLUP, {"u": U})}
    res["sql_recursive_rollup_all"] = {**timed(lambda: conn.execute(SQL_ROLLUP, {"u": U}).fetchall(), 20),
                                       "equals_python": sql == py}
    res["subtree_rollup_subject"] = {**timed(lambda: model.subtree_rollup(conn, U, big)),
                                     "equals_python": list(model.subtree_rollup(conn, U, big).values()) == py[big],
                                     "subtree_size": subject_sizes[big]}
    res["lesson_context_deep_node"] = timed(lambda: model.lesson_context(conn, U, deep))
    ctx = model.lesson_context(conn, U, deep)
    res["lesson_context_sample_keys"] = {k: (len(v) if isinstance(v, list) else v) for k, v in ctx.items()
                                         if k != "node"}

    # placement-track retrieval over the whole library, built from the snapshot (is FTS5 needed?)
    sys.path.insert(0, str(Path(__file__).parent.parent / "placement"))
    import lib as plib  # the placement track's prototype

    def bm25_from_db():
        L = plib.Library()
        for r in conn.execute("SELECT id, parent_id, title, summary, learner_context FROM nodes WHERE user_id = ?", (U,)):
            L.nodes[str(r[0])] = plib.Node(id=str(r[0]), title=r[2], summary=r[3],
                                           parent=None if r[1] is None else str(r[1]), context=r[4])
        return plib.BM25(L).scores("capital gains tax on selling a 3D printing business")
    res["placement_bm25_build_and_query"] = timed(bm25_from_db, 5)

    # --- writes
    def place_subject(c):
        pid = model.start_placement(c, U, "topic", "I'm learning 3D printing, I have a Bambu printer")
        ops = [{"op": "create", "key": "root", "parent": None, "title": "Knitting", "summary": "Yarn craft.",
                "difficulty": 1, "learner_context": "beginner"}]
        for a in range(5):
            ops.append({"op": "create", "key": f"a{a}", "parent": "root", "title": f"Knitting area {a}", "difficulty": 2})
            for k in range(5 if a < 4 else 4):
                ops.append({"op": "create", "key": f"a{a}k{k}", "parent": f"a{a}", "title": f"Stitch {a}.{k}", "difficulty": 2})
        existing = [r[0] for r in c.execute("SELECT id FROM nodes WHERE parent_id IS NOT NULL ORDER BY id LIMIT 8 OFFSET 700")]
        ops += [{"op": "link", "src": f"a{i % 5}k0", "dst": e, "kind": "builds_on" if i % 2 else "related",
                 "why": "synthetic"} for i, e in enumerate(existing)]
        return model.apply_ops(c, U, pid, ops)
    t, out = timed_write(src, place_subject)
    res["placement_write_30_nodes_8_links"] = {**t, "created": len(out["created"]), "links": len(out["links"]),
                                               "rejected": len(out["rejected"])}

    def umbrella(c):
        pid = model.start_placement(c, U, "topic", "science")
        ops = [{"op": "create", "key": "U", "parent": None, "title": "Natural Sciences", "difficulty": 1}]
        ops += [{"op": "move", "id": s, "to": "U"} for s in subjects[1:4]]
        ops += [{"op": "create", "key": f"x{i}", "parent": "U", "title": f"Science area {i}"} for i in range(5)]
        res_ = model.apply_ops(c, U, pid, ops)
        t0 = time.perf_counter()
        model.undo_placement(c, U, pid)
        undo_ms = (time.perf_counter() - t0) * 1000
        return {**res_, "undo_ms": round(undo_ms, 3),
                "subjects_top_level_again": c.execute(
                    f"SELECT COUNT(*) FROM nodes WHERE parent_id IS NULL AND id IN ({','.join(map(str, subjects[1:4]))})"
                ).fetchone()[0],
                "nodes_after": c.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]}
    t, out = timed_write(src, umbrella)
    res["umbrella_move_3_subjects_then_undo"] = {**t, "undo_ms_last": out["undo_ms"],
                                                  "subjects_top_level_again": out["subjects_top_level_again"],
                                                  "nodes_after_undo": out["nodes_after"]}

    t, _ = timed_write(src, lambda c: model.move_node(c, U, big, area_of_other))
    res["move_subtree_adjacency"] = {**t, "subtree_size": subject_sizes[big]}

    def closure_move(c):
        c.executescript(CLOSURE)
        t0 = time.perf_counter()
        with c:
            for q in CLOSURE_MOVE:
                c.execute(q, {"n": big, "p": area_of_other})
        ms = (time.perf_counter() - t0) * 1000
        ok = {r[0]: list(r[1:]) for r in c.execute(CLOSURE_ROLLUP, {"u": U})} == model.rollups(
            {r[0]: r[1] for r in c.execute("SELECT id, parent_id FROM nodes")}, model.stages(c, U))[1]
        roll = timed(lambda: c.execute(CLOSURE_ROLLUP, {"u": U}).fetchall(), 20)
        return ms, ok, roll, c.execute("SELECT COUNT(*) FROM node_paths").fetchone()[0]
    _, (ms, ok, roll, paths) = timed_write(src, closure_move, n=5)
    res["closure_table_alternative"] = {"move_ms": round(ms, 3), "rollup_all": roll,
                                        "rollup_equals_python_after_move": ok, "rows": paths}

    t, _ = timed_write(src, lambda c: model.add_link(c, U, deep, area_of_other, "builds_on", "x"))
    res["add_link_builds_on"] = t

    t, out = timed_write(src, lambda c: (model.delete_subtree(c, U, big),
                                         c.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]))
    res["delete_subject_cascade"] = {**t, "deleted_nodes": out[0]["deleted"], "attempts_left": out[1],
                                     "attempts_before": res["library"]["attempts"]}

    item = conn.execute("SELECT id, set_id FROM practice_items WHERE local_id = 'final' AND set_id NOT IN"
                        " (SELECT set_id FROM set_results) LIMIT 1").fetchone()

    def answer_and_gate(c):
        aid, first = model.record_graded_attempt(c, U, item["id"], {"text": "because"}, 0.8, True, {})
        return model.decide_basics_gate(c, U, item["set_id"], aid)
    t, out = timed_write(src, answer_and_gate)
    res["attempt_plus_basics_gate"] = {**t, "gate": out}

    positions = [{"id": i, "x": float(i), "y": float(-i)} for i in parent]
    t, _ = timed_write(src, lambda c: model.set_positions(c, U, positions), n=10)
    res["set_positions_all_2004"] = t
    conn.close()
    return res


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), indent=1))
