import json
import random
import sqlite3
import time

import pytest

import model
from model import Conflict, LOCAL_USER as U


@pytest.fixture
def conn(tmp_path):
    c = model.connect(tmp_path / "edu.sqlite")
    yield c
    c.close()


def place(conn, ops, text="t", **kw):
    return model.apply_ops(conn, U, model.start_placement(conn, U, "topic", text), ops, **kw)


def tree(conn, spec, parent=None):
    """spec: {"title": {children...}} -> {title: id}"""
    ids = {}
    for title, kids in spec.items():
        ids[title] = model._insert_node(conn, U, parent, title)
        ids.update(tree(conn, kids, ids[title]))
    conn.commit()
    return ids


def add_lesson(conn, node_id, status="ready"):
    lid = f"L{node_id}{random.randrange(10**6)}"
    now = time.time()
    with conn:
        conn.execute("INSERT INTO lessons (id, node_id, kind, status, stage, error, created_at, updated_at)"
                     " VALUES (?, ?, 'concept', ?, NULL, NULL, ?, ?)", (lid, node_id, status, now, now))
    return lid


def basics_set(conn, node_id, n_mcq=4):
    lid = add_lesson(conn, node_id)
    manifest = {"checkpoints": [{"id": "c0", "kind": "prediction", "question": "?", "options": ["a", "b", "c"],
                                 "time": 1.0, "rewatch_scene": "s1"}] +
                               [{"id": f"c{i + 1}", "kind": "check", "question": "?", "options": ["a", "b", "c"],
                                 "time": 2.0 + i, "rewatch_scene": "s1"} for i in range(n_mcq)]}
    key = {c["id"]: {"kind": c["kind"], "correct_choice": 0, "feedback": ["", "", ""]} for c in manifest["checkpoints"]}
    sid = model.import_lesson_set(conn, lid, f"S{lid}", manifest, key, {"question": "Explain", "criteria": []})
    items = {r["local_id"]: r["id"] for r in conn.execute("SELECT id, local_id FROM practice_items WHERE set_id = ?", (sid,))}
    return lid, sid, items


def answer(conn, item_id, ok):
    return model.record_graded_attempt(conn, U, item_id, {"choice": 0}, float(ok), ok, {})[0]


def by_id(snap):
    return {n["id"]: n for n in snap["nodes"]}


# ---------------------------------------------------------------- placements


def test_undoing_an_umbrella_returns_adopted_subjects_instead_of_cascading_into_them(conn):
    ids = tree(conn, {"Black holes": {"Event horizons": {}}, "Exoplanets": {"Transits": {}}, "Chess": {}})
    lesson = add_lesson(conn, ids["Event horizons"])
    res = place(conn, [
        {"op": "create", "key": "U", "parent": None, "title": "Astronomy"},
        {"op": "move", "id": ids["Black holes"], "to": "U"},
        {"op": "move", "id": ids["Exoplanets"], "to": "U"},
        {"op": "create", "key": "stars", "parent": "U", "title": "Stars"},
    ])
    astro = res["key_to_id"]["U"]
    assert by_id(model.snapshot(conn, U))[ids["Event horizons"]]["depth"] == 2

    model.undo_placement(conn, U, conn.execute("SELECT MAX(id) FROM placements").fetchone()[0])

    snap = by_id(model.snapshot(conn, U))
    assert astro not in snap and res["key_to_id"]["stars"] not in snap
    assert snap[ids["Black holes"]]["parent_id"] is None and snap[ids["Exoplanets"]]["parent_id"] is None
    assert snap[ids["Event horizons"]]["depth"] == 1
    assert snap[ids["Event horizons"]]["lesson"]["id"] == lesson


def test_undo_is_refused_once_later_work_hangs_off_the_placement(conn):
    res = place(conn, [{"op": "create", "key": "r", "parent": None, "title": "Cooking"},
                       {"op": "create", "key": "a", "parent": "r", "title": "Knife skills"}])
    pid = conn.execute("SELECT MAX(id) FROM placements").fetchone()[0]
    later = model._insert_node(conn, U, res["key_to_id"]["a"], "Julienne")
    conn.commit()
    with pytest.raises(Conflict, match="added under"):
        model.undo_placement(conn, U, pid)
    conn.execute("DELETE FROM nodes WHERE id = ?", (later,))
    conn.commit()
    add_lesson(conn, res["key_to_id"]["a"])
    with pytest.raises(Conflict, match="lessons or practice"):
        model.undo_placement(conn, U, pid)
    assert conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0] == 2


def test_a_bad_create_aborts_the_whole_placement_but_a_bad_link_is_only_skipped(conn):
    ids = tree(conn, {"Math": {"Calculus": {}}})
    with pytest.raises(Conflict):
        place(conn, [{"op": "create", "key": "x", "parent": None, "title": "Taxes"},
                     {"op": "create", "key": "y", "parent": "nope", "title": "Brackets"}])
    assert conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0] == 2
    res = place(conn, [{"op": "create", "key": "x", "parent": ids["Calculus"], "title": "Chain rule"},
                       {"op": "link", "src": "x", "dst": ids["Math"], "kind": "builds_on"},
                       {"op": "link", "src": "x", "dst": "missing", "kind": "related"}])
    assert len(res["created"]) == 1 and res["links"] == [] and len(res["rejected"]) == 2
    assert "ancestor" in res["rejected"][0]["reason"]


# ---------------------------------------------------------------- structure and links


def test_moves_into_the_own_subtree_are_refused_and_depths_follow_a_move(conn):
    ids = tree(conn, {"Finance": {"Investing": {"Private equity": {"LBOs": {}}}}, "Business": {}})
    with pytest.raises(Conflict):
        model.move_node(conn, U, ids["Investing"], ids["LBOs"])
    model.move_node(conn, U, ids["Private equity"], ids["Business"])
    snap = by_id(model.snapshot(conn, U))
    assert snap[ids["LBOs"]]["depth"] == 2 and snap[ids["Private equity"]]["parent_id"] == ids["Business"]


def test_the_database_refuses_a_parent_owned_by_another_user(conn):
    conn.execute("INSERT INTO users (id, handle, created_at) VALUES (2, 'other', 0)")
    theirs = conn.execute("INSERT INTO nodes (user_id, title, created_at) VALUES (2, 'Theirs', 0)").lastrowid
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO nodes (user_id, parent_id, title, created_at) VALUES (1, ?, 'Mine', 0)", (theirs,))
    with pytest.raises(model.NotFound):
        model.add_link(conn, U, theirs, theirs, "related")


def test_link_rules_pairs_are_unique_builds_on_is_acyclic_related_is_symmetric(conn):
    ids = tree(conn, {"A": {}, "B": {}, "C": {}, "P": {"Q": {}}})
    a, b, c = ids["A"], ids["B"], ids["C"]
    model.add_link(conn, U, a, b, "builds_on")
    model.add_link(conn, U, b, c, "builds_on")
    with pytest.raises(Conflict, match="cycle"):
        model.add_link(conn, U, c, a, "builds_on")
    with pytest.raises(Conflict, match="already linked"):
        model.add_link(conn, U, b, a, "related")
    with pytest.raises(Conflict, match="ancestor"):
        model.add_link(conn, U, ids["Q"], ids["P"], "builds_on")
    model.add_link(conn, U, c, a, "related")
    assert tuple(conn.execute("SELECT src_id, dst_id FROM links WHERE kind = 'related'").fetchone()) == (a, c)


def test_deleting_a_subtree_cascades_everything_under_it_but_not_while_a_lesson_generates(conn):
    ids = tree(conn, {"Physics": {"Mechanics": {"Momentum": {}}}, "Math": {}})
    _, sid, items = basics_set(conn, ids["Momentum"])
    answer(conn, items["c1"], True)
    model.add_link(conn, U, ids["Momentum"], ids["Math"], "builds_on")
    busy = add_lesson(conn, ids["Mechanics"], status="running")
    with pytest.raises(Conflict, match=busy):
        model.delete_subtree(conn, U, ids["Physics"])
    conn.execute("UPDATE lessons SET status = 'failed' WHERE id = ?", (busy,))
    conn.commit()
    assert model.delete_subtree(conn, U, ids["Physics"]) == {"deleted": 3}
    for t in ("lessons", "practice_sets", "practice_items", "attempts", "links"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0, t
    assert [n["title"] for n in model.snapshot(conn, U)["nodes"]] == ["Math"]


# ---------------------------------------------------------------- practice, stages, rollups


def test_basics_gate_counts_first_graded_attempts_and_unanswered_checks_as_wrong(conn):
    ids = tree(conn, {"Topic": {}})
    _, sid, items = basics_set(conn, ids["Topic"], n_mcq=4)
    answer(conn, items["c0"], False)  # prediction: never scored
    for c in ("c1", "c2"):
        answer(conn, items[c], True)
    answer(conn, items["c3"], False)
    answer(conn, items["c3"], True)   # a later retry does not replace the first attempt
    final = answer(conn, items["final"], True)
    gate = model.decide_basics_gate(conn, U, sid, final)   # c4 unanswered -> 2/4
    assert gate == {"passed": False, "mcq_accuracy": 0.5, "attempt_id": final}
    answer(conn, items["c4"], True)
    assert model.decide_basics_gate(conn, U, sid, final)["passed"] is False  # decided once
    node = by_id(model.snapshot(conn, U))[ids["Topic"]]
    assert node["stage"] == "started" and node["lesson"]["gate_failed"] is True

    _, sid2, items2 = basics_set(conn, ids["Topic"], n_mcq=1)  # a retake is a new lesson and set
    answer(conn, items2["c1"], True)
    assert model.decide_basics_gate(conn, U, sid2, answer(conn, items2["final"], True))["passed"] is True
    node = by_id(model.snapshot(conn, U))[ids["Topic"]]
    assert node["stage"] == "learned" and node["lesson"]["gate_failed"] is False


def test_rollup_matches_a_brute_force_count_on_random_forests(conn):
    r = random.Random(3)
    parent: dict[int, int | None] = {}
    for i in range(1, 400):
        parent[i] = None if i < 5 or r.random() < 0.02 else r.randrange(1, i)
    stage = {i: r.randrange(5) for i in parent if r.random() < 0.5}
    depth, counts = model.rollups(parent, stage)

    def under(i, a):
        while i is not None:
            if i == a:
                return True
            i = parent[i]
        return False

    for a in r.sample(sorted(parent), 60):
        members = [i for i in parent if under(i, a)]
        assert counts[a] == [len(members)] + [sum(stage.get(i, 0) >= k for i in members) for k in range(1, 5)]
        d, x = 0, parent[a]
        while x is not None:
            d, x = d + 1, parent[x]
        assert depth[a] == d


def test_connect_refuses_a_v1_database(tmp_path):
    path = tmp_path / "v1.sqlite"
    c = sqlite3.connect(path)
    c.executescript("CREATE TABLE nodes (id INTEGER PRIMARY KEY); CREATE TABLE edges (src, dst);")
    c.close()
    with pytest.raises(RuntimeError, match="v1 database"):
        model.connect(path)
