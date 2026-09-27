"""edu.store: the synthesis prototype's tests (docs/v2/synthesis/test_model.py, test_synthesis.py) ported to the
store's API, plus the functions that are new in the store (gates, reveals, lesson creation and context, detail)."""

import json
import random
import sqlite3
import time

import pytest

from edu import db, store
from edu.store import Conflict, NotFound

U = db.LOCAL_USER


def place(conn, ops, text="t", **kw):
    return store.apply_ops(conn, U, store.start_placement(conn, U, "topic", text), ops, **kw)


def tree(conn, spec, parent=None):
    """spec: {"title": {children...}} -> {title: id}"""
    ids = {}
    for title, kids in spec.items():
        ids[title] = store.create_node(conn, U, title, parent)
        ids.update(tree(conn, kids, ids[title]))
    return ids


def add_lesson(conn, node_id, status="ready"):
    lid = f"L{node_id}{random.randrange(10**6)}"
    store.create_lesson(conn, U, lid, node_id)
    store.set_lesson_status(conn, lid, status)
    return lid


def basics_set(conn, node_id, n_mcq=4):
    lid = add_lesson(conn, node_id, status="running")
    manifest = {"checkpoints": [{"id": "c0", "kind": "prediction", "question": "?", "options": ["a", "b", "c"],
                                 "time": 1.0, "rewatch_scene": "s1"}] +
                               [{"id": f"c{i + 1}", "kind": "check", "question": "?", "options": ["a", "b", "c"],
                                 "time": 2.0 + i, "rewatch_scene": "s1"} for i in range(n_mcq)]}
    key = {c["id"]: {"kind": c["kind"], "correct_choice": 0, "feedback": ["", "", ""]} for c in manifest["checkpoints"]}
    sid = store.import_lesson_set(conn, U, lid, f"S{lid}", manifest, key, {"question": "Explain", "criteria": []})
    items = {r["local_id"]: r["id"] for r in conn.execute("SELECT id, local_id FROM practice_items WHERE set_id = ?", (sid,))}
    return lid, sid, items


def answer(conn, item_id, ok):
    return store.record_graded_attempt(conn, U, item_id, {"choice": 0}, float(ok), ok, {})[0]


def by_id(snap):
    return {n["id"]: n for n in snap["nodes"]}


def pos(conn, ids):
    return {r["id"]: (r["x"], r["y"]) for r in conn.execute(
        f"SELECT id, x, y FROM nodes WHERE id IN ({','.join('?' * len(ids))})", ids)}


SPEC = {"title": "Size an LBO", "level": "apply", "hints": ["Start from the entry equity.", "Debt paydown adds up."],
        "reference_solution": "MOIC 2.62x", "rubric": [], "numeric_fields": []}


def assignment_set(conn, node_id, rung="advanced"):
    sid = store.import_assignment_set(conn, U, node_id, f"A{random.randrange(10**6)}", rung, SPEC,
                                      {"title": SPEC["title"], "level": "apply"})
    item = conn.execute("SELECT id FROM practice_items WHERE set_id = ?", (sid,)).fetchone()[0]
    return sid, item


def submit(conn, item_id, passed):
    aid = store.start_attempt(conn, U, item_id, {"text": "my work"})
    store.finish_attempt(conn, U, aid, score=0.9 if passed else 0.3, passed=passed, grade={"feedback": ""})
    return aid


# ---------------------------------------------------------------- placements (synthesis)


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
    assert by_id(store.snapshot(conn, U))[ids["Event horizons"]]["depth"] == 2

    store.undo_placement(conn, U, conn.execute("SELECT MAX(id) FROM placements").fetchone()[0])

    snap = by_id(store.snapshot(conn, U))
    assert astro not in snap and res["key_to_id"]["stars"] not in snap
    assert snap[ids["Black holes"]]["parent_id"] is None and snap[ids["Exoplanets"]]["parent_id"] is None
    assert snap[ids["Event horizons"]]["depth"] == 1
    assert snap[ids["Event horizons"]]["lesson"]["id"] == lesson


def test_undo_is_refused_once_later_work_hangs_off_the_placement(conn):
    res = place(conn, [{"op": "create", "key": "r", "parent": None, "title": "Cooking"},
                       {"op": "create", "key": "a", "parent": "r", "title": "Knife skills"}])
    pid = conn.execute("SELECT MAX(id) FROM placements").fetchone()[0]
    later = store.create_node(conn, U, "Julienne", res["key_to_id"]["a"])
    with pytest.raises(Conflict, match="added under"):
        store.undo_placement(conn, U, pid)
    store.delete_subtree(conn, U, later)
    add_lesson(conn, res["key_to_id"]["a"])
    with pytest.raises(Conflict, match="lessons or practice"):
        store.undo_placement(conn, U, pid)
    assert conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0] == 2


def test_undo_guards_what_it_created_inside_a_subject_it_adopted(conn):
    ids = tree(conn, {"Private Equity": {"LBO": {}}})
    res = place(conn, [{"op": "create", "key": "u", "parent": None, "title": "Finance"},
                       {"op": "move", "id": ids["Private Equity"], "to": "u"},
                       {"op": "create", "key": "fund", "parent": ids["Private Equity"], "title": "Fund structures"}])
    pid = conn.execute("SELECT MAX(id) FROM placements").fetchone()[0]
    fund = res["key_to_id"]["fund"]
    later = store.create_node(conn, U, "Carried interest", fund)
    with pytest.raises(Conflict, match=f"node {later} was added under node {fund}"):
        store.undo_placement(conn, U, pid)
    store.delete_subtree(conn, U, later)
    lesson = add_lesson(conn, fund)
    with pytest.raises(Conflict, match=f"node {fund} has lessons or practice"):
        store.undo_placement(conn, U, pid)
    assert store.get_lesson(conn, U, lesson)["node_id"] == fund

    store.delete_subtree(conn, U, fund)
    store.undo_placement(conn, U, pid)
    assert {n["id"]: n["parent_id"] for n in store.snapshot(conn, U)["nodes"]} == {
        ids["Private Equity"]: None, ids["LBO"]: ids["Private Equity"]}


def test_undo_is_refused_once_an_adopted_subject_was_moved_again(conn):
    ids = tree(conn, {"Private Equity": {}, "Cooking": {}})
    finance = place(conn, [{"op": "create", "key": "u", "parent": None, "title": "Finance"},
                           {"op": "move", "id": ids["Private Equity"], "to": "u"}])["key_to_id"]["u"]
    pid = conn.execute("SELECT MAX(id) FROM placements").fetchone()[0]
    store.patch_node(conn, U, ids["Private Equity"], {"parent_id": ids["Cooking"]})
    with pytest.raises(Conflict, match="moved or deleted"):
        store.undo_placement(conn, U, pid)
    assert {n["id"]: n["parent_id"] for n in store.snapshot(conn, U)["nodes"]} == {
        finance: None, ids["Cooking"]: None, ids["Private Equity"]: ids["Cooking"]}
    assert {k: store.list_placements(conn, U)[0][k] for k in ("status", "undoable")} == {
        "status": "applied", "undoable": False}


def test_undo_restores_the_sibling_order_of_adopted_subjects(conn):
    ids = tree(conn, {"Cooking": {}, "Private Equity": {}, "Taxes": {}, "Wine": {}})

    def top_level():
        return [tuple(r) for r in conn.execute("SELECT id, ord FROM nodes WHERE parent_id IS NULL ORDER BY ord, id")]

    before = top_level()
    place(conn, [{"op": "create", "key": "u", "parent": None, "title": "Finance"},
                 {"op": "move", "id": ids["Taxes"], "to": "u"},
                 {"op": "move", "id": ids["Private Equity"], "to": "u"}])
    store.undo_placement(conn, U, conn.execute("SELECT MAX(id) FROM placements").fetchone()[0])
    assert top_level() == before


def test_apply_ops_keeps_the_stored_decision_unless_it_is_given_one(conn):
    kept = store.start_placement(conn, U, "topic", "Finance")
    store.set_placement_status(conn, U, kept, "awaiting_choice", decision={"action": "umbrella"})
    store.apply_ops(conn, U, kept, [{"op": "create", "key": "u", "parent": None, "title": "Finance"}])
    replaced = store.start_placement(conn, U, "topic", "Wine")
    store.set_placement_status(conn, U, replaced, "generating", decision={"action": "attach"})
    store.apply_ops(conn, U, replaced, [{"op": "create", "key": "w", "parent": None, "title": "Wine"}],
                    decision={"action": "new_subject"})
    assert {p["id"]: p["decision"] for p in store.list_placements(conn, U)} == {
        kept: {"action": "umbrella"}, replaced: {"action": "new_subject"}}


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


def test_placements_start_locating_and_unknown_statuses_are_refused(conn):
    pid = store.start_placement(conn, U, "topic", "wine")
    assert conn.execute("SELECT status FROM placements WHERE id = ?", (pid,)).fetchone()[0] == "locating"
    for ok in ("awaiting_choice", "generating", "cancelled"):
        conn.execute("UPDATE placements SET status = ? WHERE id = ?", (ok, pid))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE placements SET status = 'running' WHERE id = ?", (pid,))


# ---------------------------------------------------------------- structure, links, positions (synthesis)


def test_moves_into_the_own_subtree_are_refused_and_depths_follow_a_move(conn):
    ids = tree(conn, {"Finance": {"Investing": {"Private equity": {"LBOs": {}}}}, "Business": {}})
    with pytest.raises(Conflict):
        store.patch_node(conn, U, ids["Investing"], {"parent_id": ids["LBOs"]})
    store.patch_node(conn, U, ids["Private equity"], {"parent_id": ids["Business"]})
    snap = by_id(store.snapshot(conn, U))
    assert snap[ids["LBOs"]]["depth"] == 2 and snap[ids["Private equity"]]["parent_id"] == ids["Business"]


def test_the_database_refuses_a_parent_owned_by_another_user(conn):
    conn.execute("INSERT INTO users (id, handle, created_at) VALUES (2, 'other', 0)")
    theirs = conn.execute("INSERT INTO nodes (user_id, title, created_at) VALUES (2, 'Theirs', 0)").lastrowid
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO nodes (user_id, parent_id, title, created_at) VALUES (1, ?, 'Mine', 0)", (theirs,))
    with pytest.raises(NotFound):
        store.add_link(conn, U, theirs, theirs, "related")


def test_link_rules_pairs_are_unique_builds_on_is_acyclic_related_is_symmetric(conn):
    ids = tree(conn, {"A": {}, "B": {}, "C": {}, "P": {"Q": {}}})
    a, b, c = ids["A"], ids["B"], ids["C"]
    store.add_link(conn, U, a, b, "builds_on")
    store.add_link(conn, U, b, c, "builds_on")
    with pytest.raises(Conflict, match="cycle"):
        store.add_link(conn, U, c, a, "builds_on")
    with pytest.raises(Conflict, match="already linked"):
        store.add_link(conn, U, b, a, "related")
    with pytest.raises(Conflict, match="ancestor"):
        store.add_link(conn, U, ids["Q"], ids["P"], "builds_on")
    assert store.add_link(conn, U, c, a, "related") == {"id": 3, "src_id": a, "dst_id": c, "kind": "related", "why": ""}
    assert tuple(conn.execute("SELECT src_id, dst_id FROM links WHERE kind = 'related'").fetchone()) == (a, c)


def test_deleting_a_subtree_cascades_everything_under_it_but_not_while_a_lesson_generates(conn):
    ids = tree(conn, {"Physics": {"Mechanics": {"Momentum": {}}}, "Math": {}})
    _, sid, items = basics_set(conn, ids["Momentum"])
    answer(conn, items["c1"], True)
    store.add_link(conn, U, ids["Momentum"], ids["Math"], "builds_on")
    busy = add_lesson(conn, ids["Mechanics"], status="running")
    with pytest.raises(Conflict, match=busy):
        store.delete_subtree(conn, U, ids["Physics"])
    store.set_lesson_status(conn, busy, "failed")
    assert store.delete_subtree(conn, U, ids["Physics"]) == {"deleted": 3}
    for t in ("lessons", "practice_sets", "practice_items", "attempts", "links"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0, t
    assert [n["title"] for n in store.snapshot(conn, U)["nodes"]] == ["Math"]


def test_positions_are_insert_only_and_a_second_writer_adopts_the_first(conn):
    ids = tree(conn, {"Cooking": {"Knife Skills": {}}})
    first = store.place_positions(conn, U, [{"id": ids["Cooking"], "x": 10.0, "y": 20.0, "hue": 3},
                                            {"id": ids["Knife Skills"], "x": 11.0, "y": 21.0}])
    second = store.place_positions(conn, U, [{"id": ids["Cooking"], "x": 99.0, "y": 99.0, "hue": 7}])
    assert second == [{"id": ids["Cooking"], "x": 10.0, "y": 20.0, "hue": 3}]
    assert first[1]["hue"] is None


def test_a_move_clears_the_moved_subtree_positions_only_and_undo_clears_them_again(conn):
    ids = tree(conn, {"Private Equity": {"LBO": {"Debt Schedule": {}}}, "Cooking": {"Baking": {}}})
    store.place_positions(conn, U, [{"id": i, "x": float(i), "y": float(i)} for i in ids.values()])
    r = place(conn, [{"op": "create", "key": "u", "parent": None, "title": "Finance"},
                     {"op": "move", "id": ids["Private Equity"], "to": "u"}])
    moved = [ids["Private Equity"], ids["LBO"], ids["Debt Schedule"]]
    assert set(pos(conn, moved).values()) == {(None, None)}
    assert pos(conn, [ids["Cooking"], ids["Baking"]]) == {ids["Cooking"]: (ids["Cooking"],) * 2,
                                                          ids["Baking"]: (ids["Baking"],) * 2}
    store.place_positions(conn, U, [{"id": i, "x": 1.0, "y": 2.0} for i in moved + r["created"]])
    pid = conn.execute("SELECT MAX(id) FROM placements").fetchone()[0]
    store.undo_placement(conn, U, pid)
    assert set(pos(conn, moved).values()) == {(None, None)}
    assert conn.execute("SELECT parent_id FROM nodes WHERE id = ?", (ids["Private Equity"],)).fetchone()[0] is None


def test_reveals_and_tutor_qa_cascade_with_the_subtree_and_their_lookups_use_an_index(conn):
    ids = tree(conn, {"Geometry": {"Voronoi": {}}})
    lid = add_lesson(conn, ids["Voronoi"])
    now = time.time()
    with conn:
        conn.execute("INSERT INTO practice_sets (id, node_id, rung, lesson_id, created_at) VALUES ('A1', ?, 'advanced',"
                     " NULL, ?)", (ids["Voronoi"], now))
        item = conn.execute("INSERT INTO practice_items (set_id, local_id, ord, kind, prompt, answer_key)"
                            " VALUES ('A1', 'q1', 0, 'assignment', '{}', '{}')").lastrowid
        conn.execute("INSERT INTO reveals VALUES (?, ?, 'solution', 0, ?)", (U, item, now))
        conn.execute("INSERT INTO tutor_qa (user_id, lesson_id, t, question, via, answer, see_beat, created_at)"
                     " VALUES (?, ?, 124.0, 'why?', 'voice', 'because', 's3b4', ?)", (U, lid, now))
    for sql in ("SELECT 1 FROM reveals WHERE item_id = ?", "SELECT 1 FROM tutor_qa WHERE lesson_id = ?"):
        plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, (1,)))
        assert plan.startswith("SEARCH"), plan
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO practice_items (set_id, local_id, ord, kind, prompt, answer_key)"
                     " VALUES ('A1', 'q2', 1, 'numeric', '{}', '{}')")
    assert store.delete_subtree(conn, U, ids["Geometry"]) == {"deleted": 2}
    assert conn.execute("SELECT (SELECT COUNT(*) FROM reveals) + (SELECT COUNT(*) FROM tutor_qa)").fetchone()[0] == 0


def test_snapshot_carries_hue_and_no_pinned(conn):
    ids = tree(conn, {"Wine": {}})
    store.place_positions(conn, U, [{"id": ids["Wine"], "x": 0.0, "y": 0.0, "hue": 5}])
    node = store.snapshot(conn, U)["nodes"][0]
    assert node["hue"] == 5 and "pinned" not in node and node["depth"] == 0


# ---------------------------------------------------------------- practice, stages, rollups (synthesis)


def test_basics_gate_counts_first_graded_attempts_and_unanswered_checks_as_wrong(conn):
    ids = tree(conn, {"Topic": {}})
    _, sid, items = basics_set(conn, ids["Topic"], n_mcq=4)
    answer(conn, items["c0"], False)  # prediction: never scored
    for c in ("c1", "c2"):
        answer(conn, items[c], True)
    answer(conn, items["c3"], False)
    answer(conn, items["c3"], True)   # a later retry does not replace the first attempt
    final = answer(conn, items["final"], True)
    gate = store.decide_basics_gate(conn, U, sid)   # c4 unanswered -> 2/4
    assert gate == {"passed": False, "mcq_accuracy": 0.5, "score": 1.0, "attempt_id": final}
    answer(conn, items["c4"], True)
    assert store.decide_basics_gate(conn, U, sid)["passed"] is False  # decided once
    node = by_id(store.snapshot(conn, U))[ids["Topic"]]
    assert node["stage"] == "started" and node["lesson"]["gate_failed"] is True

    _, sid2, items2 = basics_set(conn, ids["Topic"], n_mcq=1)  # a retake is a new lesson and set
    answer(conn, items2["c1"], True)
    answer(conn, items2["final"], True)
    assert store.decide_basics_gate(conn, U, sid2)["passed"] is True
    node = by_id(store.snapshot(conn, U))[ids["Topic"]]
    assert node["stage"] == "learned" and node["lesson"]["gate_failed"] is False


def test_rollup_matches_a_brute_force_count_on_random_forests():
    r = random.Random(3)
    parent: dict[int, int | None] = {}
    for i in range(1, 400):
        parent[i] = None if i < 5 or r.random() < 0.02 else r.randrange(1, i)
    stage = {i: r.randrange(5) for i in parent if r.random() < 0.5}
    depth, counts = store.rollups(parent, stage)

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


# ---------------------------------------------------------------- new in the store


def test_the_basics_gate_is_not_decided_before_a_graded_final(conn):
    _, sid, items = basics_set(conn, tree(conn, {"Topic": {}})["Topic"])
    for c in ("c1", "c2", "c3", "c4"):
        answer(conn, items[c], True)
    with pytest.raises(Conflict, match="no graded final"):
        store.decide_basics_gate(conn, U, sid)
    assert conn.execute("SELECT COUNT(*) FROM set_results").fetchone()[0] == 0


def test_a_pass_after_the_solution_is_assisted_and_does_not_pass_the_set(conn):
    node = tree(conn, {"LBO": {}})["LBO"]
    sid, item = assignment_set(conn, node)
    with pytest.raises(Conflict, match="first graded attempt"):
        store.reveal(conn, U, item, "solution")
    assert store.decide_assignment_gate(conn, U, submit(conn, item, passed=False)) is None
    assert store.reveal(conn, U, item, "solution") == {"reference_solution": "MOIC 2.62x"}
    assisted = submit(conn, item, passed=True)
    assert json.loads(conn.execute("SELECT meta FROM attempts WHERE id = ?", (assisted,)).fetchone()[0]) == {
        "assisted": True}
    assert store.decide_assignment_gate(conn, U, assisted) is None
    assert conn.execute("SELECT COUNT(*) FROM set_results").fetchone()[0] == 0
    assert by_id(store.snapshot(conn, U))[node]["stage"] == "started"


@pytest.mark.parametrize("rung, stage", [("advanced", "practiced"), ("assignment", "mastered")])
def test_an_earlier_failing_attempt_does_not_block_a_later_unassisted_pass(conn, rung, stage):
    node = tree(conn, {"LBO": {}})["LBO"]
    sid, item = assignment_set(conn, node, rung)
    store.reveal(conn, U, item, "hint")  # hints never make an attempt assisted
    assert store.decide_assignment_gate(conn, U, submit(conn, item, passed=False)) is None
    passing = submit(conn, item, passed=True)
    assert store.decide_assignment_gate(conn, U, passing) == {"passed": True, "score": 0.9, "attempt_id": passing}
    submit(conn, item, passed=False)  # a later failure changes nothing
    assert store.decide_assignment_gate(conn, U, passing)["attempt_id"] == passing
    assert by_id(store.snapshot(conn, U))[node]["stage"] == stage


def test_hints_open_one_at_a_time_until_none_are_left(conn):
    _, item = assignment_set(conn, tree(conn, {"LBO": {}})["LBO"])
    assert store.reveal(conn, U, item, "hint") == {"n": 0, "hint": SPEC["hints"][0]}
    assert store.reveal(conn, U, item, "hint") == {"n": 1, "hint": SPEC["hints"][1]}
    with pytest.raises(NotFound, match="no more hints"):
        store.reveal(conn, U, item, "hint")


def test_attempts_finish_once_and_only_graded_ones_count_as_first(conn):
    _, sid, items = basics_set(conn, tree(conn, {"Topic": {}})["Topic"])
    failed = store.start_attempt(conn, U, items["final"], {"text": "a"}, {"via": "voice"})
    assert store.finish_attempt(conn, U, failed, error="LLMError: timeout") is False
    graded = store.start_attempt(conn, U, items["final"], {"text": "b"}, {"via": "typed"})
    assert store.finish_attempt(conn, U, graded, score=0.8, passed=True, grade={}) is True
    with pytest.raises(Conflict, match="already graded"):
        store.finish_attempt(conn, U, graded, score=0.1, passed=False)
    later = store.start_attempt(conn, U, items["final"], {"text": "c"})
    assert store.finish_attempt(conn, U, later, score=0.9, passed=True) is False
    rows = conn.execute("SELECT status, error, meta FROM attempts ORDER BY id").fetchall()
    assert [(r["status"], r["error"]) for r in rows] == [("failed", "LLMError: timeout"), ("graded", None),
                                                          ("graded", None)]
    assert json.loads(rows[0]["meta"]) == {"via": "voice", "assisted": False}
    assert store.decide_basics_gate(conn, U, sid)["attempt_id"] == graded


def test_active_lessons_list_running_first_then_the_queue_in_order_without_a_stale_stage(conn):
    ids = tree(conn, {"A": {}, "B": {}, "C": {}, "D": {}})
    first_queued = add_lesson(conn, ids["A"], status="queued")
    running = add_lesson(conn, ids["B"], status="running")
    resumed = add_lesson(conn, ids["C"], status="running")
    store.set_lesson_stage(conn, resumed, "scenes")
    store.set_lesson_status(conn, resumed, "failed", "boom")
    store.set_lesson_status(conn, resumed, "queued")
    add_lesson(conn, ids["D"], status="ready")
    store.set_lesson_stage(conn, running, "tts")

    assert [(r["id"], r["title"], r["status"], r["stage"]) for r in store.list_active_lessons(conn, U)] == [
        (running, "B", "running", "tts"), (first_queued, "A", "queued", None), (resumed, "C", "queued", None)]


def test_fail_interrupted_fails_work_in_flight_but_leaves_awaiting_choice_alone(conn):
    ids = tree(conn, {"A": {}, "B": {}, "C": {}})
    queued, running, ready = (add_lesson(conn, ids[t], status=s) for t, s in (("A", "queued"), ("B", "running"),
                                                                                   ("C", "ready")))
    placements = {s: store.start_placement(conn, U, "topic", s) for s in ("locating", "awaiting_choice", "generating")}
    for s, pid in placements.items():
        store.set_placement_status(conn, U, pid, s)
    _, _, items = basics_set(conn, ids["C"])
    grading = store.start_attempt(conn, U, items["final"], {"text": "x"})
    answer(conn, items["c1"], True)

    failed = store.fail_interrupted(conn)
    assert {k: sorted(v) for k, v in failed.items()} == {
        "lessons": sorted([queued, running]),
        "placements": [placements["locating"], placements["generating"]],
        "attempts": [grading],
    }
    lessons = dict(conn.execute("SELECT id, status FROM lessons").fetchall())
    assert lessons[queued] == lessons[running] == "failed" and lessons[ready] == "ready"
    assert conn.execute("SELECT error FROM lessons WHERE id = ?", (queued,)).fetchone()[0].startswith("interrupted")
    statuses = dict(conn.execute("SELECT id, status FROM placements").fetchall())
    assert statuses == {placements["locating"]: "failed", placements["awaiting_choice"]: "awaiting_choice",
                        placements["generating"]: "failed"}
    assert tuple(conn.execute("SELECT status, error FROM attempts WHERE id = ?", (grading,)).fetchone()) == (
        "failed", "interrupted")
    assert conn.execute("SELECT COUNT(*) FROM attempts WHERE status = 'graded'").fetchone()[0] == 1
    assert store.fail_interrupted(conn) == {"lessons": [], "placements": [], "attempts": []}


@pytest.mark.parametrize("difficulty, tier", [(1, "basics"), (2, "basics"), (3, "intermediate"), (4, "advanced")])
def test_create_lesson_sets_the_tier_from_difficulty_and_the_kind_from_children(conn, difficulty, tier):
    leaf = store.create_node(conn, U, "Leaf", difficulty=difficulty)
    parent = store.create_node(conn, U, "Parent", difficulty=difficulty)
    store.create_node(conn, U, "Child", parent)
    assert store.create_lesson(conn, U, "leaflesson01", leaf) == {"id": "leaflesson01", "kind": "concept", "tier": tier}
    assert store.create_lesson(conn, U, "parentless01", parent)["kind"] == "overview"
    store.create_node(conn, U, "Grew a child later", leaf)  # the kind is fixed at creation
    assert store.get_lesson(conn, U, "leaflesson01")["kind"] == "concept"
    assert store.lesson_context(conn, U, leaf)["lesson_kind"] == "overview"  # a new lesson would be an overview


def test_lesson_context_places_the_node_in_the_library_with_tier_request_and_learner_context(conn):
    pid = store.start_placement(conn, U, "topic", "I'm learning 3D printing, I have a Bambu printer")
    k = store.apply_ops(conn, U, pid, [
        {"op": "create", "key": "p", "parent": None, "title": "3D Printing", "summary": "Making things layer by layer.",
         "difficulty": 1, "learner_context": "owns a Bambu Lab printer"},
        {"op": "create", "key": "m", "parent": "p", "title": "Materials", "summary": "What filaments are made of.",
         "learner_context": "prints mostly PLA"},
        {"op": "create", "key": "pla", "parent": "m", "title": "PLA", "summary": "Polylactic acid.", "difficulty": 3},
        {"op": "create", "key": "petg", "parent": "m", "title": "PETG", "summary": "Tougher, stringier."},
    ])["key_to_id"]
    expand = store.start_placement(conn, U, "expand", "", anchor_id=k["pla"])
    deep = store.apply_ops(conn, U, expand, [
        {"op": "create", "key": "g", "parent": k["pla"], "title": "Glass transition", "summary": "Softens near 60 C.",
         "difficulty": 3}])["key_to_id"]["g"]
    chem = tree(conn, {"Chemistry": {"Polymers": {}}, "Cooking": {"Fermentation": {}}})
    store.add_link(conn, U, k["pla"], chem["Polymers"], "builds_on", "PLA is a polymer")
    store.add_link(conn, U, k["petg"], k["pla"], "builds_on", "compare with PLA first")
    store.add_link(conn, U, chem["Fermentation"], k["pla"], "related", "lactic acid comes from fermentation")
    _, sid, items = basics_set(conn, chem["Polymers"], n_mcq=1)
    answer(conn, items["c1"], True)
    answer(conn, items["final"], True)
    store.decide_basics_gate(conn, U, sid)

    assert store.lesson_context(conn, U, k["pla"]) == {
        "node": {"id": k["pla"], "title": "PLA", "summary": "Polylactic acid.", "difficulty": 3},
        "lesson_kind": "overview",
        "tier": "intermediate",
        "path": [{"id": k["p"], "title": "3D Printing", "summary": "Making things layer by layer."},
                 {"id": k["m"], "title": "Materials", "summary": "What filaments are made of."}],
        "learner_context": ["prints mostly PLA", "owns a Bambu Lab printer"],
        "request": "I'm learning 3D printing, I have a Bambu printer",
        "children": [{"id": deep, "title": "Glass transition", "stage": "new", "summary": "Softens near 60 C."}],
        "siblings": [{"id": k["petg"], "title": "PETG", "stage": "new"}],
        "builds_on": [{"id": chem["Polymers"], "title": "Polymers", "stage": "learned", "summary": "",
                       "path": "Chemistry", "why": "PLA is a polymer"}],
        "built_on_by": [{"id": k["petg"], "title": "PETG", "stage": "new", "path": "3D Printing > Materials"}],
        "related": [{"id": chem["Fermentation"], "title": "Fermentation", "stage": "new", "path": "Cooking",
                     "why": "lactic acid comes from fermentation"}],
    }
    # a plain expand has no words of its own: its nodes carry the request that created their branch
    deep_context = store.lesson_context(conn, U, deep)
    assert deep_context["request"] == "I'm learning 3D printing, I have a Bambu printer"
    assert (deep_context["lesson_kind"], deep_context["tier"]) == ("concept", "intermediate")
    assert store.lesson_context(conn, U, chem["Polymers"])["request"] is None  # made by hand


def test_node_detail_carries_path_children_links_lessons_sets_and_placement(conn):
    pid = store.start_placement(conn, U, "topic", "private equity")
    k = store.apply_ops(conn, U, pid, [
        {"op": "create", "key": "pe", "parent": None, "title": "Private Equity"},
        {"op": "create", "key": "lbo", "parent": "pe", "title": "LBO", "learner_context": "works in PE"},
        {"op": "create", "key": "b", "parent": "lbo", "title": "Debt schedule", "ord": 1},
        {"op": "create", "key": "a", "parent": "lbo", "title": "Entry valuation", "ord": 0},
    ])["key_to_id"]
    other = store.create_node(conn, U, "Accounting")
    link = store.add_link(conn, U, k["lbo"], other, "builds_on", "reads statements")
    old, sid, items = basics_set(conn, k["lbo"], n_mcq=1)
    answer(conn, items["c1"], True)
    answer(conn, items["final"], True)
    store.decide_basics_gate(conn, U, sid)
    newer = add_lesson(conn, k["lbo"], status="queued")
    conn.execute("UPDATE lessons SET created_at = created_at + 10 WHERE id = ?", (newer,))
    conn.commit()
    advanced, _ = assignment_set(conn, k["lbo"])
    conn.execute("UPDATE practice_sets SET created_at = created_at + 20 WHERE id = ?", (advanced,))
    conn.commit()

    detail = store.node_detail(conn, U, k["lbo"])
    assert {key: detail[key] for key in list(detail)[:14]} == store.node_view(conn, U, k["lbo"]) == \
        by_id(store.snapshot(conn, U))[k["lbo"]]
    assert detail["depth"] == 1 and detail["stage"] == "learned" and detail["lesson"]["id"] == newer
    assert detail["learner_context"] == "works in PE"
    assert detail["path"] == [{"id": k["pe"], "title": "Private Equity"}]
    assert [c["title"] for c in detail["children"]] == ["Entry valuation", "Debt schedule"]
    assert detail["links"] == [{**link, "src_title": "LBO", "dst_title": "Accounting"}]
    assert [lesson["id"] for lesson in detail["lessons"]] == [newer, old]
    assert [(s["id"], s["rung"], s["result"] and s["result"]["passed"]) for s in detail["practice_sets"]] == [
        (advanced, "advanced", None), (sid, "basics", True)]
    assert detail["practice_sets"][1]["result"]["detail"]["mcq_accuracy"] == 1.0
    assert detail["placement"] == {"id": pid, "text": "private equity"}
    assert store.node_detail(conn, U, other)["placement"] is None
    with pytest.raises(NotFound):
        store.node_detail(conn, U, 999)


def test_import_lesson_set_marks_the_lesson_ready_only_with_its_set(conn):
    node = tree(conn, {"Topic": {}})["Topic"]
    lid = add_lesson(conn, node, status="running")
    twice = {"checkpoints": [{"id": "c1", "kind": "check", "question": "?", "options": ["a"], "time": 1.0,
                              "rewatch_scene": "s1"}] * 2}
    key = {"c1": {"kind": "check", "correct_choice": 0, "feedback": [""]}}
    with pytest.raises(sqlite3.IntegrityError):
        store.import_lesson_set(conn, U, lid, "S1", twice, key, {"question": "?"})
    assert store.get_lesson(conn, U, lid)["status"] == "running"
    assert conn.execute("SELECT COUNT(*) FROM practice_sets").fetchone()[0] == 0
    store.import_lesson_set(conn, U, lid, "S1", {"checkpoints": twice["checkpoints"][:1]}, key, {"question": "?"})
    lesson = store.get_lesson(conn, U, lid)
    assert (lesson["status"], lesson["set_id"]) == ("ready", "S1")
    assert [(r["local_id"], r["kind"]) for r in conn.execute("SELECT * FROM practice_items ORDER BY ord")] == [
        ("c1", "mcq"), ("final", "written")]


def test_patch_node_changes_fields_and_moves_only_when_the_parent_changes(conn):
    ids = tree(conn, {"A": {"A1": {}}, "B": {}})
    store.place_positions(conn, U, [{"id": i, "x": 1.0, "y": 1.0} for i in ids.values()])
    store.patch_node(conn, U, ids["A1"], {"parent_id": ids["A"], "title": "  Renamed ", "learner_context": "x",
                                          "expandable": False, "summary": "s"})
    row = conn.execute("SELECT * FROM nodes WHERE id = ?", (ids["A1"],)).fetchone()
    assert (row["title"], row["learner_context"], row["expandable"], row["summary"], row["x"]) == (
        "Renamed", "x", 0, "s", 1.0)
    store.patch_node(conn, U, ids["A"], {"parent_id": ids["B"]})
    assert set(pos(conn, [ids["A"], ids["A1"]]).values()) == {(None, None)} and pos(conn, [ids["B"]])[ids["B"]] == (1.0, 1.0)
    store.patch_node(conn, U, ids["A"], {"ord": 7})
    assert tuple(conn.execute("SELECT parent_id, ord FROM nodes WHERE id = ?", (ids["A"],)).fetchone()) == (ids["B"], 7)
    with pytest.raises(NotFound):
        store.patch_node(conn, U, ids["A"], {"parent_id": 999})


def test_placement_status_listing_and_an_unknown_placement(conn):
    first = store.start_placement(conn, U, "topic", "wine")
    second = store.start_placement(conn, U, "expand", "", anchor_id=4)
    store.set_placement_status(conn, U, first, "awaiting_choice", decision={"action": "umbrella"})
    store.set_placement_status(conn, U, first, "failed", error="LLMError: timeout")
    listed = store.list_placements(conn, U)
    assert [(p["id"], p["status"], p["decision"], p["error"], p["undoable"]) for p in listed] == [
        (second, "locating", None, None, False), (first, "failed", {"action": "umbrella"}, "LLMError: timeout", False)]
    assert [p["id"] for p in store.list_placements(conn, U, limit=1)] == [second]
    with pytest.raises(NotFound):
        store.set_placement_status(conn, U, 999, "failed")
    with pytest.raises(NotFound):
        store.apply_ops(conn, U, 999, [{"op": "create", "key": "x", "parent": None, "title": "Orphan"}])
    assert conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0] == 0


def test_tutor_questions_are_kept_per_lesson_in_order(conn):
    lid = add_lesson(conn, tree(conn, {"Voronoi": {}})["Voronoi"])
    first = store.add_tutor_qa(conn, U, lid, 12.5, "why a bisector?", "voice", "because", "s1b2")
    second = store.add_tutor_qa(conn, U, lid, 40.0, "and three points?", "typed", "circumcentre", None)
    assert [(q["id"], q["question"], q["see_beat"]) for q in store.list_tutor_qa(conn, U, lid)] == [
        (first, "why a bisector?", "s1b2"), (second, "and three points?", None)]
    with pytest.raises(NotFound):
        store.list_tutor_qa(conn, U, "nope")
