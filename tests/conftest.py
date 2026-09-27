"""Fixtures: an isolated data dir per test, and fake edu.pipeline / edu.grading (no network, no LLM)."""

import asyncio
import json
import sys
import types
from contextlib import closing
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from edu import config, db
from edu.schemas import (
    Beat,
    Checkpoint,
    ColorRole,
    Criterion,
    FinalQuestion,
    GradeResult,
    LessonPlan,
    Option,
    ScenePlan,
)
from edu.server import create_app

pytest_plugins = ["conftest_render"]

BASE_URL = "http://127.0.0.1:8000"


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "DB_PATH", data / "edu.sqlite")
    monkeypatch.setattr(config, "LESSONS_DIR", data / "lessons")
    monkeypatch.setattr(config, "PRACTICE_DIR", data / "practice")
    monkeypatch.setattr(config, "UPLOADS_DIR", data / "uploads")
    monkeypatch.setattr(config, "LLM_LOG", data / "llm_calls.jsonl")
    monkeypatch.setattr(config, "WEB_DIST", tmp_path / "dist")
    return data


@pytest.fixture
def conn():
    with closing(db.connect()) as c:
        yield c


def sample_plan() -> LessonPlan:
    def options(correct: int) -> list[Option]:
        return [Option(text=f"option {i}", correct=i == correct, feedback=f"feedback {i}") for i in range(3)]

    def checkpoint(cid: str, kind: str, after: str, correct: int) -> Checkpoint:
        return Checkpoint(
            id=cid, kind=kind, after_beat=after, question=f"question {cid}", options=options(correct), rewatch_scene="s1"
        )

    return LessonPlan(
        title="The chain rule",
        hook="Why do rates multiply?",
        learning_goals=["differentiate compositions"],
        misconceptions=["the derivative of f(g(x)) is f'(g'(x))"],
        color_roles=[ColorRole(symbol="g", color="BLUE", meaning="inner function")],
        shared_setup="",
        scenes=[
            ScenePlan(
                id=f"s{s}",
                title=f"scene {s}",
                goal="goal",
                beats=[
                    Beat(id=f"s{s}b{b}", sentences=["Some words about why the two rates multiply."], diagram="math",
                         visual="picture")
                    for b in (1, 2)
                ],
            )
            for s in (1, 2)
        ],
        checkpoints=[
            checkpoint("p1", "prediction", "s1b1", 1),
            checkpoint("c1", "check", "s1b2", 0),
            checkpoint("c2", "check", "s2b1", 1),
            checkpoint("c3", "check", "s2b1", 2),
            checkpoint("c4", "check", "s2b2", 0),
        ],
        final_question=FinalQuestion(
            question="Explain the chain rule.",
            reference_answer="Rates multiply: (f o g)' = f'(g(x)) g'(x).",
            criteria=[Criterion(id="k1", kind="required", description="rates multiply", weight=1.0, critical=True)],
        ),
        sources=["https://example.org/chain-rule"],
    )


@pytest.fixture
def plan() -> LessonPlan:
    return sample_plan()


class FakeAI:
    """Stands in for the ai agent's modules; records calls and tracks how many run at once."""

    def __init__(self) -> None:
        self.delay = 0.0
        self.running = {"lesson": 0}
        self.peak = {"lesson": 0}
        self.lesson_calls: list[str] = []
        self.contexts: dict[str, dict] = {}
        self.lesson_error: Exception | None = None
        self.plan = sample_plan()
        self.write_manifest = True
        self.emit_from_thread = False
        self.grade_result = GradeResult(score=0.9, passed=True, verdicts=[], feedback="Clear and correct.")
        self.grade_error: Exception | None = None
        self.graded: list[str] = []

    async def _track(self, kind: str) -> None:
        self.running[kind] += 1
        self.peak[kind] = max(self.peak[kind], self.running[kind])
        await asyncio.sleep(self.delay)
        self.running[kind] -= 1

    async def generate_lesson(self, lesson_id: str, emit) -> None:
        self.lesson_calls.append(lesson_id)
        lesson_dir = config.LESSONS_DIR / lesson_id
        self.contexts[lesson_id] = json.loads((lesson_dir / "context.json").read_text())
        emit({"stage": "plan", "status": "start", "message": "planning"})
        if self.emit_from_thread:
            await asyncio.to_thread(emit, {"stage": "tts", "status": "progress", "message": "from a thread"})
        await self._track("lesson")
        if self.lesson_error is not None:
            raise self.lesson_error
        plan = self.plan
        (lesson_dir / "plan.json").write_text(plan.model_dump_json())
        key = {
            c.id: {
                "kind": c.kind,
                "correct_choice": next(i for i, o in enumerate(c.options) if o.correct),
                "feedback": [o.feedback for o in c.options],
            }
            for c in plan.checkpoints
        }
        (lesson_dir / "answer_key.json").write_text(json.dumps(key))
        (lesson_dir / "lesson.mp4").write_bytes(bytes(range(256)) * 40)
        if self.write_manifest:
            checkpoints = [
                {"id": c.id, "kind": c.kind, "time": 10.0 * (i + 1), "question": c.question,
                 "options": [o.text for o in c.options], "rewatch_scene": c.rewatch_scene}
                for i, c in enumerate(plan.checkpoints)
            ]
            manifest = {"lesson_id": lesson_id, "title": plan.title, "video": f"/media/lessons/{lesson_id}/lesson.mp4",
                        "checkpoints": checkpoints, "final_question": {"question": plan.final_question.question}}
            (lesson_dir / "manifest.json").write_text(json.dumps(manifest))
        emit({"stage": "assemble", "status": "done", "message": "lesson.mp4 written"})

    async def grade(self, final_question: FinalQuestion, answer: str, *, lesson_id: str | None = None) -> GradeResult:
        self.graded.append(answer)
        if self.grade_error is not None:
            raise self.grade_error
        return self.grade_result


@pytest.fixture
def ai(monkeypatch: pytest.MonkeyPatch) -> FakeAI:
    fake = FakeAI()
    for name, attr, fn in (
        ("edu.pipeline", "generate_lesson", fake.generate_lesson),
        ("edu.grading", "grade", fake.grade),
    ):
        module = types.ModuleType(name)
        setattr(module, attr, fn)
        monkeypatch.setitem(sys.modules, name, module)
    return fake


@pytest.fixture
def client(ai: FakeAI):
    with TestClient(create_app(), base_url=BASE_URL) as c:
        yield c


@pytest.fixture
def wait_job(client: TestClient):
    """Block until a job ends; returns its final job event."""

    def wait(job_id: str) -> dict:
        async def last_event() -> dict:
            async for event in client.app.state.jobs.follow(job_id):
                pass
            return event

        async def bounded() -> dict:
            return await asyncio.wait_for(last_event(), 5)

        return client.portal.call(bounded)

    return wait
