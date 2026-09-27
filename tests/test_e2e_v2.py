"""The lesson pipeline's Apply task through the lesson job and the HTTP routes: written alongside narration and the
scenes for a concept lesson, imported with the lesson, absent for an overview, non-fatal when it fails (and then
written by the practice ladder), and cancelled with the lesson. The pipeline's own stages are stand-ins here (they
are tested in test_ai_pipeline.py); the orchestration in edu.pipeline.generate_lesson and the job are real."""

import asyncio
import json
import logging
from contextlib import closing
from pathlib import Path

import pytest
from conftest import BASE_URL, sample_plan
from starlette.testclient import TestClient

from edu import assignments, config, db, pipeline, store
from edu.assignments import AssignmentSpec
from edu.server import create_app

LBO = AssignmentSpec.model_validate_json(
    (Path(__file__).resolve().parent / "fixtures/uploads/trials/specs/lbo.json").read_text())


class Pipeline:
    """Stand-ins for the plan, tts, scenes and assemble stages, and for edu.assignments.make_spec."""

    def __init__(self) -> None:
        self.spec_calls: list[dict] = []
        self.spec_error: Exception | None = None
        self.spec_hold = False  # make_spec waits until cancelled
        self.spec_after_assemble = False  # make_spec finishes only after assemble has returned
        self.spec_started = asyncio.Event()
        self.spec_cancelled = asyncio.Event()
        self.assembled = asyncio.Event()
        self.scenes_error: Exception | None = None
        self.row_stage_after_spec_started: str | None = None
        self.row_status_as_spec_finished: str | None = None

    async def plan_stage(self, lesson_dir, lesson_id, context, ev):
        ev("plan", "start", "planning")
        plan = sample_plan()
        (lesson_dir / "plan.json").write_text(plan.model_dump_json())
        return plan

    async def tts_stage(self, lesson_dir, plan, ev):
        ev("tts", "start", "narrating")
        if json.loads((lesson_dir / "context.json").read_text())["lesson_kind"] == "concept":
            # the Apply task is written while the lesson narrates (a sequential stage would time out here)
            await asyncio.wait_for(self.spec_started.wait(), 2)
            with closing(db.connect()) as conn:
                self.row_stage_after_spec_started = conn.execute(
                    "SELECT stage FROM lessons WHERE id = ?", (lesson_dir.name,)).fetchone()[0]
        ev("tts", "done", "narrated")
        return {}

    async def scenes_stage(self, lesson_dir, lesson_id, plan, timing, ev):
        ev("scenes", "start", "building")
        if self.scenes_error is not None:
            raise self.scenes_error
        ev("scenes", "done", "built")

    async def assemble(self, lesson_dir, lesson_id, plan, context, ev):
        key = {c.id: {"kind": c.kind, "correct_choice": next(i for i, o in enumerate(c.options) if o.correct),
                      "feedback": [o.feedback for o in c.options]} for c in plan.checkpoints}
        (lesson_dir / "answer_key.json").write_text(json.dumps(key))
        checkpoints = [{"id": c.id, "kind": c.kind, "time": 10.0 * (i + 1), "question": c.question,
                        "options": [o.text for o in c.options], "rewatch_scene": c.rewatch_scene}
                       for i, c in enumerate(plan.checkpoints)]
        (lesson_dir / "manifest.json").write_text(json.dumps({
            "lesson_id": lesson_id, "title": plan.title, "video": f"/media/lessons/{lesson_id}/lesson.mp4",
            "checkpoints": checkpoints, "final_question": {"question": plan.final_question.question}}))
        ev("assemble", "done", "assembled")
        self.assembled.set()

    async def make_spec(self, context, plan, level, stem, lesson_id=None):
        self.spec_calls.append({"kind": context["lesson_kind"], "plan_title": plan["title"], "level": level,
                                "stem": stem, "lesson_id": lesson_id})
        self.spec_started.set()
        if self.spec_hold:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.spec_cancelled.set()
                raise
        if self.spec_after_assemble:
            await self.assembled.wait()
            with closing(db.connect()) as conn:
                self.row_status_as_spec_finished = conn.execute(
                    "SELECT status FROM lessons WHERE id = ?", (Path(stem).parent.name,)).fetchone()[0]
        if self.spec_error is not None:
            raise self.spec_error
        Path(f"{stem}.json").write_text(LBO.model_dump_json())
        return LBO


@pytest.fixture
def stages(monkeypatch) -> Pipeline:
    fake = Pipeline()
    monkeypatch.setattr(pipeline, "_plan_stage", fake.plan_stage)
    monkeypatch.setattr(pipeline, "_tts_stage", fake.tts_stage)
    monkeypatch.setattr(pipeline, "_scenes_stage", fake.scenes_stage)
    monkeypatch.setattr(pipeline, "_assemble", fake.assemble)
    monkeypatch.setattr(assignments, "make_spec", fake.make_spec)
    return fake


@pytest.fixture
def client(stages):
    with TestClient(create_app(), base_url=BASE_URL) as c:
        yield c


def wait_job(client, job_id: str) -> dict:
    async def last() -> dict:
        async for event in client.app.state.jobs.follow(job_id):
            pass
        return event

    return client.portal.call(lambda: asyncio.wait_for(last(), 5))


def lesson_events(client, lesson_id: str) -> list[dict]:
    jobs = client.app.state.jobs
    return [e for _, e in jobs.bus._buffer if e["type"] == "lesson" and e["lesson_id"] == lesson_id]


def generate(client, node_id: int) -> tuple[str, dict]:
    started = client.post(f"/api/nodes/{node_id}/lesson").json()
    return started["lesson_id"], wait_job(client, started["job_id"])


def test_a_concept_lesson_writes_its_apply_task_alongside_narration_and_imports_it_with_the_lesson(client, stages,
                                                                                                   monkeypatch):
    node = client.post("/api/nodes", json={"title": "LBO returns"}).json()["id"]
    rungs_when_marked_ready = []
    import_lesson_set = store.import_lesson_set

    def spy(conn, user_id, lesson_id, *args):  # the import that marks the lesson ready
        with closing(db.connect()) as other:  # what a concurrent request reads at that moment
            rungs_when_marked_ready.append(
                [r[0] for r in other.execute("SELECT rung FROM practice_sets WHERE node_id = ?", (node,))])
        return import_lesson_set(conn, user_id, lesson_id, *args)

    monkeypatch.setattr(store, "import_lesson_set", spy)
    lesson_id, done = generate(client, node)
    assert done["status"] == "done"
    # the Apply set is committed before the lesson is marked ready, so no reader sees a ready lesson without it
    assert rungs_when_marked_ready == [["advanced"]]
    assert stages.spec_calls == [{"kind": "concept", "plan_title": sample_plan().title, "level": "apply",
                                  "stem": config.LESSONS_DIR / lesson_id / "assignment.apply", "lesson_id": lesson_id}]
    # the lessons row keeps the lesson's own stage while the Apply task is written beside it
    assert stages.row_stage_after_spec_started == "tts"
    basics, apply = done["result"]["set_ids"]
    detail = client.get(f"/api/nodes/{node}").json()
    assert {(s["id"], s["rung"], s["lesson_id"]) for s in detail["practice_sets"]} == {
        (basics, "basics", lesson_id), (apply, "advanced", None)}
    task = client.get(f"/api/sets/{apply}").json()["items"]
    assert [(i["local_id"], i["kind"]) for i in task] == [("task", "assignment")]
    assert task[0]["prompt"] == assignments.learner_view(LBO)
    assert client.get(f"/api/lessons/{lesson_id}").json()["status"] == "ready"
    stages_seen = [(e["stage"], e["status"]) for e in lesson_events(client, lesson_id) if e["stage"] == "assignment"]
    assert stages_seen == [("assignment", "start"), ("assignment", "done")]


def test_an_apply_task_still_being_written_when_the_video_is_assembled_is_awaited_and_imported(client, stages):
    node = client.post("/api/nodes", json={"title": "LBO returns"}).json()["id"]
    stages.spec_after_assemble = True
    lesson_id, done = generate(client, node)
    assert done["status"] == "done"
    assert stages.row_status_as_spec_finished == "running"  # not ready while the task was still being written
    basics, apply = done["result"]["set_ids"]
    assert client.get(f"/api/sets/{apply}").json()["items"][0]["prompt"] == assignments.learner_view(LBO)
    stages_seen = [(e["stage"], e["status"]) for e in lesson_events(client, lesson_id) if e["stage"] == "assignment"]
    assert stages_seen == [("assignment", "start"), ("assignment", "done")]


def test_a_resumed_lesson_imports_the_apply_task_it_already_wrote_without_writing_it_again(client, stages):
    node = client.post("/api/nodes", json={"title": "LBO returns"}).json()["id"]
    stages.scenes_error = pipeline.LessonError("scene s1 failed after 5 attempts")
    lesson_id, done = generate(client, node)
    assert done["status"] == "error"
    assert (config.LESSONS_DIR / lesson_id / "assignment.apply.json").is_file()
    assert client.get(f"/api/nodes/{node}").json()["practice_sets"] == []

    stages.scenes_error = None
    resumed, done = generate(client, node)
    assert (resumed, done["status"]) == (lesson_id, "done")
    assert len(stages.spec_calls) == 1  # the task written before the failure is kept, not written again
    rungs = sorted(s["rung"] for s in client.get(f"/api/nodes/{node}").json()["practice_sets"])
    assert rungs == ["advanced", "basics"]


def test_an_overview_lesson_gets_no_apply_task(client, stages):
    parent = client.post("/api/nodes", json={"title": "Private equity"}).json()["id"]
    client.post("/api/nodes", json={"title": "LBO returns", "parent_id": parent})
    _, done = generate(client, parent)
    assert done["status"] == "done" and len(done["result"]["set_ids"]) == 1
    assert stages.spec_calls == []
    assert [s["rung"] for s in client.get(f"/api/nodes/{parent}").json()["practice_sets"]] == ["basics"]
    assert client.post(f"/api/nodes/{parent}/practice", json={"rung": "advanced"}).status_code == 409


def test_a_failed_apply_task_leaves_the_lesson_ready_and_the_practice_ladder_writes_it(client, stages, caplog):
    node = client.post("/api/nodes", json={"title": "LBO returns"}).json()["id"]
    stages.spec_error = ValueError("the apply task's answer key failed the blind check: f1 (MOIC)")
    lesson_id, done = generate(client, node)
    assert done["status"] == "done" and len(done["result"]["set_ids"]) == 1
    assert client.get(f"/api/lessons/{lesson_id}").json()["status"] == "ready"
    assert any(r.levelno == logging.ERROR and r.name == "edu.pipeline" and lesson_id in r.getMessage()
               for r in caplog.records)
    error = [e for e in lesson_events(client, lesson_id) if (e["stage"], e["status"]) == ("assignment", "error")]
    assert len(error) == 1 and "failed the blind check" in error[0]["message"]
    assert not (config.LESSONS_DIR / lesson_id / "assignment.apply.json").exists()
    assert [s["rung"] for s in client.get(f"/api/nodes/{node}").json()["practice_sets"]] == ["basics"]

    stages.spec_error = None  # the node panel's "Get an apply task" button
    job = client.post(f"/api/nodes/{node}/practice", json={"rung": "advanced"}).json()["job_id"]
    result = wait_job(client, job)
    assert result["status"] == "done" and result["result"]["rung"] == "advanced"
    assert stages.spec_calls[-1]["lesson_id"] == lesson_id and stages.spec_calls[-1]["level"] == "apply"
    sets = client.get(f"/api/nodes/{node}").json()["practice_sets"]
    assert [s["rung"] for s in sets] == ["advanced", "basics"] and sets[0]["id"] == result["result"]["set_id"]


def test_a_lesson_that_fails_cancels_the_apply_task_still_being_written(client, stages):
    node = client.post("/api/nodes", json={"title": "LBO returns"}).json()["id"]
    stages.spec_hold = True
    stages.scenes_error = pipeline.LessonError("scene s1 failed after 5 attempts")
    lesson_id, done = generate(client, node)
    assert (done["status"], done["message"]) == ("error", "LessonError: scene s1 failed after 5 attempts")
    client.portal.call(lambda: asyncio.wait_for(stages.spec_cancelled.wait(), 2))
    assert not (config.LESSONS_DIR / lesson_id / "assignment.apply.json").exists()
    assert client.get(f"/api/lessons/{lesson_id}").json()["status"] == "failed"
