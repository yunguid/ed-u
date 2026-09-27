import errno
import json
import logging
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from edu import config, db, store
from edu.pipeline import option_order
from edu.schemas import GradeResult

U = db.LOCAL_USER
FIXTURE = Path(__file__).resolve().parents[1] / "docs" / "v2" / "fixtures" / "a96e64bbf14e"
NODE_KEYS = {"id", "parent_id", "ord", "depth", "title", "summary", "difficulty", "expandable", "x", "y", "hue",
             "stage", "lesson", "rollup"}


def graph_nodes(client):
    return {n["title"]: n for n in client.get("/api/graph").json()["nodes"]}


def ready_lesson(client, wait_job, title="Chain rule"):
    node = client.post("/api/nodes", json={"title": title}).json()
    started = client.post(f"/api/nodes/{node['id']}/lesson").json()
    assert wait_job(started["job_id"])["status"] == "done"
    return node["id"], started["lesson_id"]


def answer(client, lesson_id, cid, correct, rewatched=False):
    key = json.loads((config.LESSONS_DIR / lesson_id / "answer_key.json").read_text())[cid]
    choice = key["correct_choice"] if correct else (key["correct_choice"] + 1) % len(key["feedback"])
    response = client.post(f"/api/lessons/{lesson_id}/checkpoints/{cid}", json={"choice": choice, "rewatched": rewatched})
    assert response.status_code == 200, response.text
    return response.json()


def test_node_to_learned_lesson_end_to_end(client, wait_job, ai):
    subject = client.post("/api/nodes", json={"title": "Calculus", "difficulty": 1}).json()
    chain = client.post("/api/nodes", json={"title": "Chain rule", "parent_id": subject["id"], "difficulty": 3}).json()
    assert chain["depth"] == 1 and chain["stage"] == "new" and chain["lesson"] is None

    started = client.post(f"/api/nodes/{chain['id']}/lesson").json()
    lesson_id = started["lesson_id"]
    done = wait_job(started["job_id"])
    assert done["status"] == "done" and done["kind"] == "lesson" and done["node_id"] == chain["id"]
    (set_id,) = done["result"]["set_ids"]
    assert done["result"] == {"lesson_id": lesson_id, "set_ids": [set_id]}
    context = ai.contexts[lesson_id]
    assert (context["node"]["title"], context["lesson_kind"], context["tier"], context["request"]) == (
        "Chain rule", "concept", "intermediate", None)
    assert context["path"] == [{"id": subject["id"], "title": "Calculus", "summary": ""}]
    lesson = client.get(f"/api/lessons/{lesson_id}").json()
    assert {k: v for k, v in lesson.items() if k != "manifest"} == {
        "status": "ready", "stage": "assemble", "error": None, "kind": "concept", "tier": "intermediate",
        "set_id": set_id}
    assert lesson["manifest"]["video"] == f"/media/lessons/{lesson_id}/lesson.mp4"
    assert graph_nodes(client)["Chain rule"]["stage"] == "started"

    answer(client, lesson_id, "p1", correct=False)
    for cid in ("c1", "c2", "c3", "c4"):
        answer(client, lesson_id, cid, correct=True)
    final = client.post(f"/api/lessons/{lesson_id}/final", json={"answer": "The rates multiply.", "via": "voice"}).json()
    assert final["gate"] == {"mcq_accuracy": 1.0, "passed": True}
    assert final["score"] == 0.9 and final["passed"] is True and final["first_attempt"] is True
    assert final["reference_answer"].startswith("Rates multiply")
    assert ai.graded == ["The rates multiply."]

    nodes = graph_nodes(client)
    assert nodes["Chain rule"]["stage"] == "learned" and nodes["Chain rule"]["lesson"]["gate_failed"] is False
    assert nodes["Calculus"]["rollup"] == {"total": 2, "started": 1, "learned": 1, "practiced": 0, "mastered": 0}
    assert client.post(f"/api/nodes/{chain['id']}/lesson").json() == {"lesson_id": lesson_id, "job_id": None}
    assert ai.lesson_calls == [lesson_id]
    detail = client.get(f"/api/nodes/{chain['id']}").json()
    assert detail["practice_sets"][0]["result"]["passed"] is True
    with closing(db.connect()) as conn:
        meta = conn.execute("SELECT meta FROM attempts a JOIN practice_items i ON i.id = a.item_id"
                            " WHERE i.local_id = 'final'").fetchone()[0]
    assert json.loads(meta) == {"via": "voice", "assisted": False}


def test_checkpoint_keeps_every_attempt_but_only_the_first_counts(client, wait_job):
    node_id, lesson_id = ready_lesson(client, wait_job)
    first = answer(client, lesson_id, "c2", correct=False)
    assert first["correct"] is False and first["first_attempt"] is True
    assert first["correct_choice"] == 1
    assert first["feedback"] == ["feedback 0", "feedback 1", "feedback 2"]
    second = answer(client, lesson_id, "c2", correct=True, rewatched=True)
    assert second["correct"] is True and second["first_attempt"] is False
    with closing(db.connect()) as conn:
        rows = conn.execute("SELECT a.passed, a.meta FROM attempts a JOIN practice_items i ON i.id = a.item_id"
                            " WHERE i.local_id = 'c2' ORDER BY a.id").fetchall()
    assert [(r["passed"], json.loads(r["meta"])) for r in rows] == [(0, {"rewatched": False}), (1, {"rewatched": True})]

    bad_choice = client.post(f"/api/lessons/{lesson_id}/checkpoints/c1", json={"choice": 3, "rewatched": False})
    assert bad_choice.status_code == 422
    assert client.post(f"/api/lessons/{lesson_id}/checkpoints/c9", json={"choice": 0}).status_code == 404
    assert client.post(f"/api/lessons/{lesson_id}/checkpoints/final", json={"choice": 0}).status_code == 404
    assert client.post("/api/lessons/nope/checkpoints/c1", json={"choice": 0}).status_code == 404


@pytest.mark.parametrize(
    "check_answers, grade_passed, gate",
    [
        ({"c1": True, "c2": True, "c3": True, "c4": True}, False, {"mcq_accuracy": 1.0, "passed": False}),
        ({"c1": True, "c2": True, "c3": True, "c4": False}, True, {"mcq_accuracy": 0.75, "passed": True}),
        ({"c1": True, "c2": True, "c3": False, "c4": False}, True, {"mcq_accuracy": 0.5, "passed": False}),
        ({"c1": True, "c2": True}, True, {"mcq_accuracy": 0.5, "passed": False}),
    ],
    ids=["4of4-mcq-failed-final", "3of4-passed-final", "2of4-passed-final", "2-answered-2-skipped"],
)
def test_lesson_gate_needs_both_mcq_accuracy_and_a_passed_final(client, wait_job, ai, check_answers, grade_passed, gate):
    node_id, lesson_id = ready_lesson(client, wait_job)
    answer(client, lesson_id, "p1", correct=False)
    for cid, correct in check_answers.items():
        answer(client, lesson_id, cid, correct=correct)
    ai.grade_result = GradeResult(score=0.9 if grade_passed else 0.4, passed=grade_passed, verdicts=[], feedback="")
    final = client.post(f"/api/lessons/{lesson_id}/final", json={"answer": "my answer"}).json()
    assert final["gate"] == gate
    stage = next(n["stage"] for n in client.get("/api/graph").json()["nodes"] if n["id"] == node_id)
    assert stage == ("learned" if gate["passed"] else "started")


def test_only_the_first_final_answer_counts_toward_the_gate(client, wait_job, ai):
    node_id, lesson_id = ready_lesson(client, wait_job)
    for cid in ("c1", "c2", "c3", "c4"):
        answer(client, lesson_id, cid, correct=True)
    ai.grade_result = GradeResult(score=0.3, passed=False, verdicts=[], feedback="")
    first = client.post(f"/api/lessons/{lesson_id}/final", json={"answer": "a guess"}).json()
    assert first["first_attempt"] is True and first["gate"]["passed"] is False
    ai.grade_result = GradeResult(score=1.0, passed=True, verdicts=[], feedback="")
    pasted = client.post(f"/api/lessons/{lesson_id}/final", json={"answer": first["reference_answer"]}).json()
    assert pasted["first_attempt"] is False and pasted["passed"] is True and pasted["gate"]["passed"] is False
    node = graph_nodes(client)["Chain rule"]
    assert node["stage"] == "started" and node["lesson"]["gate_failed"] is True
    result = client.get(f"/api/nodes/{node_id}").json()["practice_sets"][0]["result"]
    assert result["passed"] is False and result["detail"]["score"] == 0.3


def test_a_lesson_without_check_checkpoints_is_gated_by_the_final_alone(client, wait_job, ai):
    ai.plan.checkpoints = ai.plan.checkpoints[:1]  # validate_plan does not require any `check` checkpoint
    node_id, lesson_id = ready_lesson(client, wait_job)
    answer(client, lesson_id, "p1", correct=False)
    final = client.post(f"/api/lessons/{lesson_id}/final", json={"answer": "my answer"}).json()
    assert final["gate"] == {"mcq_accuracy": None, "passed": True}
    assert graph_nodes(client)["Chain rule"]["stage"] == "learned"


def test_final_answer_rejects_blank_answers_bad_via_and_unknown_lessons(client, wait_job, ai):
    node_id, lesson_id = ready_lesson(client, wait_job)
    assert client.post(f"/api/lessons/{lesson_id}/final", json={"answer": "   "}).status_code == 422
    assert client.post(f"/api/lessons/{lesson_id}/final", json={"answer": "x", "via": "carrier pigeon"}).status_code == 422
    assert client.post("/api/lessons/nope/final", json={"answer": "x"}).status_code == 404
    assert ai.graded == []


def test_a_grading_failure_is_a_502_and_keeps_the_attempt_as_failed(client, wait_job, ai, caplog):
    node_id, lesson_id = ready_lesson(client, wait_job)
    ai.grade_error = RuntimeError("claude exited 1")
    response = client.post(f"/api/lessons/{lesson_id}/final", json={"answer": "my answer"})
    assert response.status_code == 502 and "claude exited 1" in response.json()["detail"]
    assert any(r.levelno == logging.ERROR and lesson_id in r.getMessage() for r in caplog.records)
    with closing(db.connect()) as conn:
        assert [tuple(r) for r in conn.execute("SELECT status, error FROM attempts")] == [
            ("failed", "RuntimeError: claude exited 1")]
        assert conn.execute("SELECT COUNT(*) FROM set_results").fetchone()[0] == 0


def test_failed_lesson_is_logged_and_resumed_under_the_same_id(client, wait_job, ai, caplog):
    node = client.post("/api/nodes", json={"title": "Fragile"}).json()
    ai.lesson_error = RuntimeError("render exploded in s2")
    started = client.post(f"/api/nodes/{node['id']}/lesson").json()
    failed = wait_job(started["job_id"])
    assert failed["status"] == "error"
    assert failed["message"] == "RuntimeError: render exploded in s2"
    assert any(r.levelno == logging.ERROR and "render exploded" in (r.exc_text or "") for r in caplog.records)
    lesson = client.get(f"/api/lessons/{started['lesson_id']}").json()
    assert lesson == {"status": "failed", "stage": "plan", "error": "RuntimeError: render exploded in s2",
                      "kind": "concept", "tier": "basics", "set_id": None, "manifest": None}
    assert client.post(f"/api/lessons/{started['lesson_id']}/checkpoints/c1", json={"choice": 0}).status_code == 409
    assert client.post(f"/api/lessons/{started['lesson_id']}/final", json={"answer": "x"}).status_code == 409

    ai.lesson_error = None
    resumed = client.post(f"/api/nodes/{node['id']}/lesson").json()
    assert resumed["lesson_id"] == started["lesson_id"] and resumed["job_id"] != started["job_id"]
    assert wait_job(resumed["job_id"])["status"] == "done"
    assert client.get(f"/api/lessons/{started['lesson_id']}").json()["status"] == "ready"
    assert ai.lesson_calls == [started["lesson_id"], started["lesson_id"]]


def test_pipeline_that_returns_without_a_manifest_fails_the_lesson(client, wait_job, ai):
    ai.write_manifest = False
    node = client.post("/api/nodes", json={"title": "Silent"}).json()
    started = client.post(f"/api/nodes/{node['id']}/lesson").json()
    failed = wait_job(started["job_id"])
    assert (failed["status"], failed["message"]) == ("error", "RuntimeError: the pipeline finished without writing manifest.json")
    assert client.get(f"/api/lessons/{started['lesson_id']}").json()["status"] == "failed"


def test_a_ready_lesson_without_its_files_is_a_clear_409_not_a_500(client, wait_job, caplog):
    _, lesson_id = ready_lesson(client, wait_job)
    (config.LESSONS_DIR / lesson_id / "manifest.json").unlink()
    response = client.get(f"/api/lessons/{lesson_id}")
    assert response.status_code == 409
    assert response.json()["detail"].startswith(f"lesson {lesson_id} is ready but its files are missing")
    assert any(r.levelno == logging.ERROR and "manifest.json is missing" in r.getMessage() for r in caplog.records)


def test_starting_a_lesson_again_while_it_is_generated_returns_its_job(client, wait_job, ai):
    ai.delay = 0.3
    first, other, second = (client.post("/api/nodes", json={"title": t}).json()["id"]
                            for t in ("Running", "Also running", "Waiting"))  # two lesson slots
    running = client.post(f"/api/nodes/{first}/lesson").json()
    also = client.post(f"/api/nodes/{other}/lesson").json()
    queued = client.post(f"/api/nodes/{second}/lesson").json()
    assert client.get(f"/api/lessons/{queued['lesson_id']}").json()["status"] == "queued"
    assert client.post(f"/api/nodes/{first}/lesson").json() == running
    assert client.post(f"/api/nodes/{second}/lesson").json() == queued
    assert client.delete(f"/api/nodes/{first}").status_code == 409  # a lesson in the subtree is being generated
    assert all(wait_job(j["job_id"])["status"] == "done" for j in (running, also, queued))
    assert ai.lesson_calls == [running["lesson_id"], also["lesson_id"], queued["lesson_id"]]


def test_a_lesson_that_failed_the_gate_is_retaken_as_a_new_lesson(client, wait_job, ai):
    ai.plan.checkpoints = ai.plan.checkpoints[:4]  # p1 + c1..c3: the plan prompt asks for 3-4 checkpoints, 1 prediction
    node_id, first = ready_lesson(client, wait_job)
    assert graph_nodes(client)["Chain rule"]["lesson"]["gate_failed"] is False
    assert client.post(f"/api/nodes/{node_id}/lesson").json() == {"lesson_id": first, "job_id": None}
    for cid, correct in (("p1", True), ("c1", False), ("c2", True), ("c3", True)):
        answer(client, first, cid, correct=correct)
    assert answer(client, first, "c1", correct=True, rewatched=True)["first_attempt"] is False
    final = client.post(f"/api/lessons/{first}/final", json={"answer": "The rates multiply."}).json()
    assert final["passed"] is True and final["gate"] == {"mcq_accuracy": 2 / 3, "passed": False}
    assert graph_nodes(client)["Chain rule"]["lesson"]["gate_failed"] is True

    retake = client.post(f"/api/nodes/{node_id}/lesson").json()
    assert retake["lesson_id"] != first and wait_job(retake["job_id"])["status"] == "done"
    assert ai.lesson_calls == [first, retake["lesson_id"]]
    node = graph_nodes(client)["Chain rule"]
    assert node["lesson"]["id"] == retake["lesson_id"] and node["stage"] == "started"
    assert node["lesson"]["gate_failed"] is False  # the web offers a retake only when the server would start one
    assert client.post(f"/api/nodes/{node_id}/lesson").json() == {"lesson_id": retake["lesson_id"], "job_id": None}
    for cid in ("c1", "c2", "c3"):
        assert answer(client, retake["lesson_id"], cid, correct=True)["first_attempt"] is True
    final = client.post(f"/api/lessons/{retake['lesson_id']}/final", json={"answer": "The rates multiply."}).json()
    assert final["gate"] == {"mcq_accuracy": 1.0, "passed": True}
    node = graph_nodes(client)["Chain rule"]
    assert node["stage"] == "learned" and node["lesson"]["gate_failed"] is False
    assert client.post(f"/api/nodes/{node_id}/lesson").json() == {"lesson_id": retake["lesson_id"], "job_id": None}


def test_a_failed_context_write_leaves_no_lesson_behind(client, wait_job, ai, monkeypatch):
    node = client.post("/api/nodes", json={"title": "Disk full"}).json()
    write_text = Path.write_text

    def disk_full(path, *args, **kwargs):
        if path.name == "context.json":
            raise OSError(errno.ENOSPC, "No space left on device")
        return write_text(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "write_text", disk_full)
        with pytest.raises(OSError):
            client.post(f"/api/nodes/{node['id']}/lesson")
    assert graph_nodes(client)["Disk full"]["lesson"] is None
    started = client.post(f"/api/nodes/{node['id']}/lesson").json()
    assert wait_job(started["job_id"])["status"] == "done"


def test_a_lesson_whose_failure_could_not_be_recorded_is_resumed(client, wait_job, ai, monkeypatch, caplog):
    node = client.post("/api/nodes", json={"title": "Locked"}).json()
    ai.lesson_error = RuntimeError("render exploded")
    set_lesson_status = store.set_lesson_status

    def locked(conn, lesson_id, status, error=None):
        if status == "failed":
            raise sqlite3.OperationalError("database is locked")
        set_lesson_status(conn, lesson_id, status, error)

    with monkeypatch.context() as m:
        m.setattr("edu.store.set_lesson_status", locked)
        started = client.post(f"/api/nodes/{node['id']}/lesson").json()
        assert wait_job(started["job_id"])["message"] == "OperationalError: database is locked"
    assert client.get(f"/api/lessons/{started['lesson_id']}").json()["status"] == "running"
    ai.lesson_error = None
    resumed = client.post(f"/api/nodes/{node['id']}/lesson").json()
    assert resumed["lesson_id"] == started["lesson_id"] and resumed["job_id"] != started["job_id"]
    assert wait_job(resumed["job_id"])["status"] == "done"
    assert any(r.levelno == logging.ERROR and "without a job" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("c2_first_right, gate", [(True, {"mcq_accuracy": 1.0, "passed": True}),
                                                   (False, {"mcq_accuracy": 2 / 3, "passed": False})])
def test_the_v1_fixture_lesson_imports_as_a_basics_set_and_its_flows_work(client, wait_job, ai, c2_first_right, gate):
    lesson_id = FIXTURE.name
    lesson_dir = config.LESSONS_DIR / lesson_id
    lesson_dir.mkdir(parents=True)
    for name in ("manifest.json", "answer_key.json", "plan.json"):
        shutil.copyfile(FIXTURE / name, lesson_dir / name)
    manifest, key, plan = (json.loads((lesson_dir / n).read_text()) for n in ("manifest.json", "answer_key.json",
                                                                              "plan.json"))
    node = client.post("/api/nodes", json={"title": "Perpendicular Bisectors"}).json()
    with closing(db.connect()) as conn:
        store.create_lesson(conn, U, lesson_id, node["id"])
        set_id = store.import_lesson_set(conn, U, lesson_id, "fixtureset01", manifest, key, plan["final_question"])
        items = [(r["local_id"], r["kind"]) for r in conn.execute(
            "SELECT local_id, kind FROM practice_items WHERE set_id = ? ORDER BY ord", (set_id,))]
        final_key = json.loads(store.lesson_item(conn, U, lesson_id, "final")["answer_key"])
    assert items == [("c1", "prediction"), ("c2", "mcq"), ("c3", "mcq"), ("c4", "mcq"), ("final", "written")]
    assert len(final_key["criteria"]) == 6
    lesson = client.get(f"/api/lessons/{lesson_id}").json()
    assert (lesson["status"], lesson["kind"], lesson["tier"], lesson["set_id"]) == ("ready", "concept", "basics", set_id)
    assert [c["id"] for c in lesson["manifest"]["checkpoints"]] == ["c1", "c2", "c3", "c4"]

    for cp in plan["checkpoints"]:  # the options are shown shuffled; the key's index and feedback follow the shown order
        shown = next(c for c in manifest["checkpoints"] if c["id"] == cp["id"])["options"]
        order = option_order(lesson_id, cp["id"], len(cp["options"]))
        assert shown == [cp["options"][i]["text"] for i in order]
        right = next(pos for pos, i in enumerate(order) if cp["options"][i]["correct"])
        wrong = (right + 1) % len(shown)
        first_right = cp["id"] != "c2" or c2_first_right
        r = client.post(f"/api/lessons/{lesson_id}/checkpoints/{cp['id']}",
                        json={"choice": right if first_right else wrong}).json()
        assert (r["correct"], r["correct_choice"], r["first_attempt"]) == (first_right, right, True)
        assert r["feedback"] == [cp["options"][i]["feedback"] for i in order]
        again = client.post(f"/api/lessons/{lesson_id}/checkpoints/{cp['id']}", json={"choice": right}).json()
        assert (again["correct"], again["first_attempt"]) == (True, False)

    final = client.post(f"/api/lessons/{lesson_id}/final", json={"answer": "The perpendicular bisector of CD."}).json()
    assert final["gate"] == gate and final["first_attempt"] is True
    assert final["reference_answer"] == plan["final_question"]["reference_answer"]
    node = graph_nodes(client)["Perpendicular Bisectors"]
    assert node["stage"] == ("learned" if gate["passed"] else "started")
    assert node["lesson"]["gate_failed"] is not gate["passed"]
    retake = client.post(f"/api/nodes/{node['id']}/lesson").json()
    assert (retake["job_id"] is None) is gate["passed"]  # a failed gate starts a retake, a passed one does not
    if retake["job_id"] is not None:
        assert retake["lesson_id"] != lesson_id and wait_job(retake["job_id"])["status"] == "done"


def test_library_routes_return_the_documented_shapes_and_codes(client):
    subject = client.post("/api/nodes", json={"title": "Cooking", "summary": "food", "difficulty": 1}).json()
    assert set(subject) == NODE_KEYS
    assert client.post("/api/nodes", json={"title": "Orphan", "parent_id": 999}).status_code == 404
    assert client.post("/api/nodes", json={"title": "  "}).status_code == 422
    assert client.post("/api/nodes", json={"title": "Hard", "difficulty": 5}).status_code == 422
    knife = client.post("/api/nodes", json={"title": "Knife skills", "parent_id": subject["id"]}).json()
    dice = client.post("/api/nodes", json={"title": "Dicing", "parent_id": knife["id"]}).json()
    chem = client.post("/api/nodes", json={"title": "Chemistry"}).json()

    link = client.post("/api/links", json={"src_id": dice["id"], "dst_id": chem["id"], "kind": "builds_on",
                                           "why": "cell walls"}).json()
    assert link == {"id": link["id"], "src_id": dice["id"], "dst_id": chem["id"], "kind": "builds_on", "why": "cell walls"}
    for body, code in (({"src_id": chem["id"], "dst_id": dice["id"], "kind": "related"}, 409),   # duplicate pair
                       ({"src_id": dice["id"], "dst_id": subject["id"], "kind": "related"}, 409),  # ancestor
                       ({"src_id": chem["id"], "dst_id": knife["id"], "kind": "builds_on"}, 200),
                       ({"src_id": knife["id"], "dst_id": chem["id"], "kind": "builds_on"}, 409),  # cycle
                       ({"src_id": 999, "dst_id": chem["id"], "kind": "related"}, 404),
                       ({"src_id": knife["id"], "dst_id": chem["id"], "kind": "prerequisite"}, 422)):
        response = client.post("/api/links", json=body)
        assert response.status_code == code, (body, response.text)
    back = client.get("/api/graph").json()["links"][-1]
    assert client.delete(f"/api/links/{back['id']}").json() == {"ok": True}
    assert client.delete(f"/api/links/{back['id']}").status_code == 404

    detail = client.get(f"/api/nodes/{dice['id']}").json()
    assert set(detail) == NODE_KEYS | {"learner_context", "path", "children", "links", "lessons", "practice_sets",
                                       "placement"}
    assert detail["path"] == [{"id": subject["id"], "title": "Cooking"}, {"id": knife["id"], "title": "Knife skills"}]
    assert detail["links"] == [{**link, "src_title": "Dicing", "dst_title": "Chemistry"}]
    assert client.get("/api/nodes/999").status_code == 404

    placed = client.post("/api/layout", json={"positions": [{"id": subject["id"], "x": 0, "y": 0, "hue": 2},
                                                            {"id": knife["id"], "x": 100.5, "y": -3},
                                                            {"id": dice["id"], "x": 120, "y": -5}]}).json()
    assert placed == {"positions": [{"id": subject["id"], "x": 0.0, "y": 0.0, "hue": 2},
                                    {"id": knife["id"], "x": 100.5, "y": -3.0, "hue": None},
                                    {"id": dice["id"], "x": 120.0, "y": -5.0, "hue": None}]}
    again = client.post("/api/layout", json={"positions": [{"id": subject["id"], "x": 9, "y": 9, "hue": 4}]}).json()
    assert again["positions"] == [{"id": subject["id"], "x": 0.0, "y": 0.0, "hue": 2}]  # insert-only
    assert client.post("/api/layout", json={"positions": [{"id": dice["id"], "x": 1, "y": 1, "hue": 12}]}).status_code == 422

    patched = client.patch(f"/api/nodes/{knife['id']}", json={"title": "Knife work", "learner_context": "left-handed",
                                                              "expandable": False}).json()
    assert (patched["title"], patched["expandable"], patched["x"]) == ("Knife work", False, 100.5)
    moved = client.patch(f"/api/nodes/{knife['id']}", json={"parent_id": chem["id"]}).json()
    assert (moved["parent_id"], moved["depth"], moved["x"], moved["y"]) == (chem["id"], 1, None, None)
    assert graph_nodes(client)["Dicing"]["x"] is None  # the moved subtree is re-placed by the client
    assert client.patch(f"/api/nodes/{chem['id']}", json={"parent_id": dice["id"]}).status_code == 409
    assert client.patch(f"/api/nodes/{chem['id']}", json={"parent_id": 999}).status_code == 404
    assert client.patch(f"/api/nodes/{chem['id']}", json={"title": None}).status_code == 422
    assert client.patch("/api/nodes/999", json={"title": "x"}).status_code == 404
    top = client.patch(f"/api/nodes/{knife['id']}", json={"parent_id": None}).json()
    assert (top["parent_id"], top["depth"]) == (None, 0)

    graph = client.get("/api/graph").json()
    assert set(graph) == {"nodes", "links"} and all(set(n) == NODE_KEYS for n in graph["nodes"])
    assert client.delete(f"/api/nodes/{knife['id']}").json() == {"deleted": 2}
    assert client.delete(f"/api/nodes/{knife['id']}").status_code == 404
    assert {n["title"] for n in client.get("/api/graph").json()["nodes"]} == {"Cooking", "Chemistry"}
    assert client.post("/api/nodes/999/lesson").status_code == 404
    assert client.get("/api/lessons/nope").status_code == 404


def test_foreign_host_and_origin_are_refused(client):
    assert client.get("/api/graph", headers={"host": "evil.example"}).status_code == 400
    assert client.get("/api/graph", headers={"host": "localhost:5173", "origin": "http://localhost:5173"}).status_code == 200
    assert client.get("/api/graph", headers={"origin": "http://127.0.0.1:8000"}).status_code == 200
    for origin in ("http://evil.example", "null", "http://127.0.0.1:9999", "https://127.0.0.1:8000"):
        response = client.post("/api/nodes", json={"title": "x"}, headers={"origin": origin})
        assert response.status_code == 403, origin
    assert client.get("/api/graph").json() == {"nodes": [], "links": []}


def test_media_supports_range_requests_and_hides_non_media_files(client, data_dir):
    lesson_dir = data_dir / "lessons" / "abc"
    lesson_dir.mkdir(parents=True)
    body = bytes(range(256)) * 40
    (lesson_dir / "lesson.mp4").write_bytes(body)
    (lesson_dir / "answer_key.json").write_text("{}")

    ranged = client.get("/media/lessons/abc/lesson.mp4", headers={"range": "bytes=1000-1999"})
    assert ranged.status_code == 206
    assert ranged.headers["content-range"] == f"bytes 1000-1999/{len(body)}"
    assert ranged.content == body[1000:2000]
    assert client.get("/media/lessons/abc/lesson.mp4").content == body
    (data_dir.parent / "outside.mp4").write_bytes(b"secret")
    (data_dir / "uploads" / "0123456789abcdef").mkdir(parents=True)
    (data_dir / "uploads" / "0123456789abcdef" / "normalized.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (data_dir / "tts_cache").mkdir()
    (data_dir / "tts_cache" / "abc.wav").write_bytes(b"RIFF")
    for path in ("lessons/abc/answer_key.json", "edu.sqlite", "lessons/abc/missing.mp4", "%2e%2e/outside.mp4",
                 "uploads/0123456789abcdef/normalized.png", "tts_cache/abc.wav", "lessons/%2e%2e/tts_cache/abc.wav"):
        assert client.get(f"/media/{path}").status_code == 404, path


def test_spa_routes_fall_back_to_index_but_api_paths_do_not(client, tmp_path):
    assert "npm run build" in client.get("/").json()["detail"]
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    for path in ("/", "/topic/linear-algebra"):
        response = client.get(path)
        assert response.status_code == 200 and response.text.startswith("<!doctype html>")
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/api/nope").status_code == 404
    (tmp_path / "secret.txt").write_text("secret")
    assert client.get("/%2e%2e/secret.txt").text.startswith("<!doctype html>")
