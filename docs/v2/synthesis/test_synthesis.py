"""Tests for the synthesis deltas on top of the data-model track's store (positions, placement status, new tables)."""
import time

import pytest

import model
from model import LOCAL_USER as U
from test_model import add_lesson, conn, place, tree  # noqa: F401  (conn is a fixture)


def pos(conn, ids):
    return {r["id"]: (r["x"], r["y"]) for r in conn.execute(
        f"SELECT id, x, y FROM nodes WHERE id IN ({','.join('?' * len(ids))})", ids)}


def test_positions_are_insert_only_and_a_second_writer_adopts_the_first(conn):
    ids = tree(conn, {"Cooking": {"Knife Skills": {}}})
    first = model.place_positions(conn, U, [{"id": ids["Cooking"], "x": 10.0, "y": 20.0, "hue": 3},
                                             {"id": ids["Knife Skills"], "x": 11.0, "y": 21.0}])
    second = model.place_positions(conn, U, [{"id": ids["Cooking"], "x": 99.0, "y": 99.0, "hue": 7}])
    assert second == [{"id": ids["Cooking"], "x": 10.0, "y": 20.0, "hue": 3}]
    assert first[1]["hue"] is None


def test_a_move_clears_the_moved_subtree_positions_only_and_undo_clears_them_again(conn):
    ids = tree(conn, {"Private Equity": {"LBO": {"Debt Schedule": {}}}, "Cooking": {"Baking": {}}})
    model.place_positions(conn, U, [{"id": i, "x": float(i), "y": float(i)} for i in ids.values()])
    r = place(conn, [{"op": "create", "key": "u", "parent": None, "title": "Finance"},
                     {"op": "move", "id": ids["Private Equity"], "to": "u"}])
    moved = [ids["Private Equity"], ids["LBO"], ids["Debt Schedule"]]
    assert set(pos(conn, moved).values()) == {(None, None)}
    assert pos(conn, [ids["Cooking"], ids["Baking"]]) == {ids["Cooking"]: (ids["Cooking"],) * 2,
                                                          ids["Baking"]: (ids["Baking"],) * 2}
    model.place_positions(conn, U, [{"id": i, "x": 1.0, "y": 2.0} for i in moved + r["created"]])
    pid = conn.execute("SELECT MAX(id) FROM placements").fetchone()[0]
    model.undo_placement(conn, U, pid)
    assert set(pos(conn, moved).values()) == {(None, None)}
    assert conn.execute("SELECT parent_id FROM nodes WHERE id = ?", (ids["Private Equity"],)).fetchone()[0] is None


def test_placements_start_locating_and_unknown_statuses_are_refused(conn):
    pid = model.start_placement(conn, U, "topic", "wine")
    assert conn.execute("SELECT status FROM placements WHERE id = ?", (pid,)).fetchone()[0] == "locating"
    for ok in ("awaiting_choice", "generating", "cancelled"):
        conn.execute("UPDATE placements SET status = ? WHERE id = ?", (ok, pid))
    with pytest.raises(Exception):
        conn.execute("UPDATE placements SET status = 'running' WHERE id = ?", (pid,))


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
    with pytest.raises(Exception):
        conn.execute("INSERT INTO practice_items (set_id, local_id, ord, kind, prompt, answer_key)"
                     " VALUES ('A1', 'q2', 1, 'numeric', '{}', '{}')")
    assert model.delete_subtree(conn, U, ids["Geometry"]) == {"deleted": 2}
    assert conn.execute("SELECT (SELECT COUNT(*) FROM reveals) + (SELECT COUNT(*) FROM tutor_qa)").fetchone()[0] == 0


def test_snapshot_carries_hue_and_no_pinned(conn):
    ids = tree(conn, {"Wine": {}})
    model.place_positions(conn, U, [{"id": ids["Wine"], "x": 0.0, "y": 0.0, "hue": 5}])
    node = model.snapshot(conn, U)["nodes"][0]
    assert node["hue"] == 5 and "pinned" not in node and node["depth"] == 0
