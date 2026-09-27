"""Synthetic library in the shape the galaxy track benchmarks: 12 subjects x 8 areas x 8 topics, about a quarter
of the topics expanded into 6 concepts (~2,000 nodes), ~300 cross-links, 300 lessons with basics sets, advanced
sets and assignments, and the learner's attempts and gate results. Built through model.py's real write paths."""

import json
import random
import sqlite3
import sys
import time
import uuid
from pathlib import Path

import model

SUBJECTS = ["Mathematics", "Physics", "Computer Science", "Biology", "Economics", "Cooking", "3D Printing",
            "History", "Music Theory", "Chemistry", "Philosophy", "Private Equity"]


def build(path: Path, seed: int = 7, attempts_scale: int = 1) -> dict:
    r = random.Random(seed)
    path.unlink(missing_ok=True)
    conn = model.connect(path)
    u = model.LOCAL_USER
    t0 = time.perf_counter()
    topics: list[int] = []
    for si, subject in enumerate(SUBJECTS):
        pid = model.start_placement(conn, u, "topic", f"I want to learn {subject}")
        ops = [{"op": "create", "key": "s", "parent": None, "title": subject, "summary": f"All of {subject}.",
                "difficulty": 1, "learner_context": "has a Bambu P1S" if subject == "3D Printing" else ""}]
        for a in range(8):
            ops.append({"op": "create", "key": f"a{a}", "parent": "s", "title": f"{subject} area {a + 1}",
                        "summary": f"Area {a + 1} of {subject}.", "difficulty": 2})
            for t in range(8):
                ops.append({"op": "create", "key": f"a{a}t{t}", "parent": f"a{a}",
                            "title": f"{subject} {a + 1}.{t + 1}", "summary": f"Topic {t + 1} in area {a + 1}.",
                            "difficulty": 1 + min(3, t // 2)})
        res = model.apply_ops(conn, u, pid, ops)
        topics += [res["key_to_id"][f"a{a}t{t}"] for a in range(8) for t in range(8)]
    for tid in r.sample(topics, 188):  # expand ~24.5% of topics into 6 concepts
        pid = model.start_placement(conn, u, "expand", "", anchor_id=tid)
        model.apply_ops(conn, u, pid, [{"op": "create", "key": f"c{c}", "parent": tid, "title": f"concept {tid}.{c}",
                                        "summary": "A concept.", "difficulty": 3} for c in range(6)])
    t_nodes = time.perf_counter() - t0

    all_ids = [row[0] for row in conn.execute("SELECT id FROM nodes")]
    deep = [row[0] for row in conn.execute(
        "SELECT id FROM nodes WHERE parent_id IS NOT NULL AND parent_id IN (SELECT id FROM nodes WHERE parent_id IS NOT NULL)")]
    made = {"builds_on": 0, "related": 0}
    rejected = 0
    while made["builds_on"] < 200 or made["related"] < 100:
        kind = "builds_on" if made["builds_on"] < 200 else "related"
        a, b = r.sample(deep, 2)
        try:
            model.add_link(conn, u, a, b, kind, "synthetic")
            made[kind] += 1
        except model.Conflict:
            rejected += 1

    # lessons: 300 nodes (20 overview lessons on area nodes), each ready with a basics set of 6 items
    areas = [row[0] for row in conn.execute(
        "SELECT id FROM nodes WHERE parent_id IN (SELECT id FROM nodes WHERE parent_id IS NULL)")]
    lesson_nodes = r.sample(areas, 20) + r.sample([t for t in deep if t not in areas], 280)
    now = time.time()
    basics = []
    for nid in lesson_nodes:
        lid = uuid.uuid4().hex[:12]
        kind = "overview" if conn.execute("SELECT 1 FROM nodes WHERE parent_id = ?", (nid,)).fetchone() else "concept"
        with conn:
            conn.execute("INSERT INTO lessons VALUES (?, ?, ?, 'ready', 'assemble', NULL, ?, ?)", (lid, nid, kind, now, now))
        manifest = {"checkpoints": [
            {"id": f"c{i + 1}", "kind": "prediction" if i == 0 else "check", "question": f"q{i}",
             "options": ["a", "b", "c"], "time": 30.0 * (i + 1), "rewatch_scene": "s1"} for i in range(5)]}
        key = {f"c{i + 1}": {"kind": "prediction" if i == 0 else "check", "correct_choice": 1,
                             "feedback": ["x", "y", "z"]} for i in range(5)}
        sid = model.import_lesson_set(conn, lid, uuid.uuid4().hex[:12], manifest, key,
                                      {"question": "Explain it.", "reference_answer": "...", "criteria": []})
        basics.append(sid)

    def add_set(nid, rung, n_items):
        sid = uuid.uuid4().hex[:12]
        with conn:
            conn.execute("INSERT INTO practice_sets VALUES (?, ?, ?, NULL, ?)", (sid, nid, rung, now))
            conn.executemany("INSERT INTO practice_items (set_id, local_id, ord, kind, prompt, answer_key)"
                             " VALUES (?, ?, ?, ?, '{}', '{}')",
                             [(sid, f"q{i + 1}", i, "assignment" if rung == "assignment" else "numeric", )
                              for i in range(n_items)])
        return sid

    advanced = [add_set(n, "advanced", 5) for n in r.sample(lesson_nodes, 80)]
    assignments = [add_set(n, "assignment", 1) for n in r.sample(lesson_nodes, 25)]

    # attempts: every item of 250 basics sets answered (some twice), then the gate; advanced and assignments too
    n_attempts = 0
    for sid in basics[:250]:
        items = conn.execute("SELECT id, kind FROM practice_items WHERE set_id = ? ORDER BY ord", (sid,)).fetchall()
        final_aid = None
        for it in items:
            for _ in range(r.choice([1, 1, 2]) * attempts_scale):
                ok = r.random() < 0.85
                aid, _first = model.record_graded_attempt(conn, u, it["id"], {"choice": 1}, float(ok), ok, {})
                n_attempts += 1
                if it["kind"] == "written" and final_aid is None:
                    final_aid = aid
        model.decide_basics_gate(conn, u, sid, final_aid)
    for sid in advanced[:60] + assignments[:20]:
        items = conn.execute("SELECT id FROM practice_items WHERE set_id = ?", (sid,)).fetchall()
        for it in items:
            for _ in range(attempts_scale):
                model.record_graded_attempt(conn, u, it["id"], {"number": 4.2}, 1.0, True, {})
                n_attempts += 1
        with conn:
            conn.execute("INSERT INTO set_results VALUES (?, ?, ?, '{}', ?)", (u, sid, int(r.random() < 0.8), now))
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("nodes", "links", "lessons", "practice_sets", "practice_items", "attempts", "set_results",
                        "placements")}
    conn.close()
    return {"counts": counts, "link_attempts_rejected": rejected, "build_nodes_s": round(t_nodes, 3),
            "db_bytes": path.stat().st_size}


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "lib2000.sqlite")
    print(json.dumps(build(out, attempts_scale=int(sys.argv[2]) if len(sys.argv) > 2 else 1), indent=1))
