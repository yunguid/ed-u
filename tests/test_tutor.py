"""The voice tutor on the delaunay1 fixture lesson (docs/v2/fixtures/delaunay1): the tutor routes with a stand-in
for edu.llm.stream_text, the context blocks, the streamed-marker handling and the transcription route."""

import json
import logging
import shutil
from contextlib import closing
from pathlib import Path

import pytest

from edu import config, db, llm, store, stt, tutor

U = db.LOCAL_USER
FIXTURE = Path(__file__).resolve().parents[1] / "docs" / "v2" / "fixtures" / "delaunay1"
SAMPLES = Path(__file__).resolve().parents[1] / "docs" / "v2" / "voice" / "samples"
LESSON_ID = "delaunay1"
S3B5_START = 134.333 + 31.0  # scene s3 starts at 134.333 s (manifest); beat s3b5 31.0 s into it (timings.json)
PROTECTED = "not answered yet: do not reveal its answer"  # the state of a checkpoint the tutor must not solve
ANSWER = ["Seed D is outside the triangle", " but inside its $circum", "circle$.\n\n[[see:s3", "b5]]\n"]


@pytest.fixture
def lesson_id(client) -> str:
    """delaunay1 as a ready v2 lesson on node Voronoi Diagrams > Delaunay Triangulation, with its basics set."""
    with closing(db.connect()) as conn:
        parent = store.create_node(conn, U, "Voronoi Diagrams")
        node = store.create_node(conn, U, "Delaunay Triangulation", parent_id=parent)
        lesson_dir = config.LESSONS_DIR / LESSON_ID
        lesson_dir.mkdir(parents=True)
        for name in ("plan.json", "manifest.json", "answer_key.json"):
            shutil.copy(FIXTURE / name, lesson_dir / name)
        (lesson_dir / "lesson.mp4").symlink_to(FIXTURE / "lesson.mp4")
        for scene in ("s1", "s2", "s3", "s4"):
            (lesson_dir / "scenes" / scene).mkdir(parents=True)
            shutil.copy(FIXTURE / "scenes" / scene / "timings.json", lesson_dir / "scenes" / scene / "timings.json")
        (lesson_dir / "context.json").write_text(json.dumps(store.lesson_context(conn, U, node)))
        store.create_lesson(conn, U, LESSON_ID, node)
        plan = json.loads((FIXTURE / "plan.json").read_text())
        store.import_lesson_set(conn, U, LESSON_ID, "delaunayset1", json.loads((FIXTURE / "manifest.json").read_text()),
                                json.loads((FIXTURE / "answer_key.json").read_text()), plan["final_question"])
    return LESSON_ID


class FakeStream:
    """Stands in for edu.llm.stream_text: records each call and yields `chunks` (or raises `error` after them)."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.chunks = ANSWER
        self.error: Exception | None = None

    async def __call__(self, **kwargs):
        self.calls.append(kwargs | {"frames": [(p, p.read_bytes()) for p in kwargs["images"]]})
        for chunk in self.chunks:
            yield chunk
        if self.error is not None:
            raise self.error


@pytest.fixture
def fake_llm(monkeypatch) -> FakeStream:
    fake = FakeStream()
    monkeypatch.setattr(llm, "stream_text", fake)
    return fake


def ask(client, lesson_id, t=262.0, question="Where do the 143 degree angles come from?", via="voice") -> list[dict]:
    response = client.post(f"/api/lessons/{lesson_id}/ask", json={"t": t, "question": question, "via": via})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return [json.loads(block.removeprefix("data: ")) for block in response.text.split("\n\n") if block]


def test_ask_streams_the_answer_without_its_marker_and_stores_the_exchange(client, lesson_id, fake_llm):
    events = ask(client, lesson_id)
    deltas = [e["text"] for e in events if e["type"] == "delta"]
    assert "".join(deltas) == "Seed D is outside the triangle but inside its $circumcircle$."
    assert not any("[" in d for d in deltas)
    done = events[-1]
    assert done["type"] == "done" and done["see_beat"] == "s3b5" and done["see_time"] == pytest.approx(S3B5_START)

    (call,) = fake_llm.calls
    assert (call["label"], call["effort"], call["interactive"], call["lesson_id"]) == ("tutor", "low", True, LESSON_ID)
    assert call["system"] == tutor.SYSTEM
    (_, before), (_, now) = frames = call["frames"]  # JPEGs at t-6 s and t: two different moments of the video
    assert [jpeg[:3] for _, jpeg in frames] == [b"\xff\xd8\xff", b"\xff\xd8\xff"] and before != now
    assert "Attached frames, in order: 6 s before the pause, at the pause." in call["prompt"]
    assert not any(path.exists() for path, _ in frames)  # deleted after the call
    assert call["prompt"].startswith("# Playback\nPaused at 4:22, ")
    assert call["prompt"].endswith("# The learner's question (speech-to-text)\nWhere do the 143 degree angles come from?")

    (row,) = client.get(f"/api/lessons/{lesson_id}/questions").json()
    assert row["id"] == done["qa_id"]
    assert (row["t"], row["question"], row["via"], row["answer"], row["see_beat"]) == (
        262.0, "Where do the 143 degree angles come from?", "voice",
        "Seed D is outside the triangle but inside its $circumcircle$.", "s3b5")
    assert row["see_time"] == pytest.approx(S3B5_START)


def test_the_next_question_carries_the_earlier_exchange_and_the_checkpoint_states(client, lesson_id, fake_llm):
    assert client.post(f"/api/lessons/{lesson_id}/checkpoints/c1", json={"choice": 1}).status_code == 200
    ask(client, lesson_id, t=200.0, question="Why does the triangle fail?", via="typed")
    ask(client, lesson_id, t=262.0)
    first, second = fake_llm.calls
    assert first["prefix"] == second["prefix"] == tutor.static_block(tutor.Lesson.load(config.LESSONS_DIR / LESSON_ID))
    assert "Earlier questions" not in first["prompt"]
    assert ("# Earlier questions in this lesson\nAt 3:20 they asked: Why does the triangle fail?\n"
            "You answered: Seed D is outside the triangle but inside its $circumcircle$.") in second["prompt"]
    assert "# The learner's question (typed)\nWhy does the triangle fail?" in first["prompt"]
    assert (f"- c1: answered\n- c2: {PROTECTED}\n- c3: {PROTECTED}\n- c4: {PROTECTED}\n"
            "- final question: upcoming: do not answer it for them") in first["prompt"]



def test_an_unanswered_check_stays_protected_at_and_after_its_time(client, lesson_id, fake_llm):
    # A chapter click lands exactly on c2 (134.333 s, the start of scene s3) and the Theater opens c2's card there,
    # with the typed box beside it; a check the learner seeked past is still asked before the final question and
    # counts for the gate. Only a prediction the video played past is done with: the narration after it gave the answer.
    for t in (77.517, 134.333, 240.0):  # c1 (a prediction) exactly; c2 exactly; past c2 and c3
        ask(client, lesson_id, t=t)
    at_c1, at_c2, past_c3 = (call["prompt"] for call in fake_llm.calls)
    assert f"- c1: {PROTECTED}\n- c2: {PROTECTED}\n" in at_c1
    assert f"- c1: skipped\n- c2: {PROTECTED}\n- c3: {PROTECTED}\n" in at_c2
    assert f"- c1: skipped\n- c2: {PROTECTED}\n- c3: {PROTECTED}\n- c4: {PROTECTED}\n" in past_c3


def test_only_this_learners_graded_answers_count_as_answered(client, lesson_id, fake_llm):
    with closing(db.connect()) as conn:
        c2 = store.lesson_item(conn, U, LESSON_ID, "c2")["id"]
        final = store.lesson_item(conn, U, LESSON_ID, "final")["id"]
        with conn:  # another account's graded answer to the same item
            conn.execute("INSERT INTO users (id, handle, created_at) VALUES (2, 'someone else', 0)")
            conn.execute("INSERT INTO attempts (user_id, item_id, answer, status, score, passed, created_at)"
                         " VALUES (2, ?, '{\"choice\": 0}', 'graded', 1, 1, 0)", (c2,))
        failed = store.start_attempt(conn, U, final, {"text": "It is the empty circle."})
        store.finish_attempt(conn, U, failed, error="the grader timed out")  # the gate still waits for a graded one
    ask(client, lesson_id, t=240.0)
    (call,) = fake_llm.calls
    assert f"- c2: {PROTECTED}\n" in call["prompt"]
    assert "- final question: upcoming: do not answer it for them" in call["prompt"]


def test_early_in_a_beat_the_tutor_also_gets_the_previous_beats_plan(client, lesson_id, fake_llm):
    # Within 6 s of a beat's start the t - 6 s frame shows the beat before, so its planned visual is described too.
    before = tutor.Lesson.load(config.LESSONS_DIR / LESSON_ID).beat("s3b4").visual
    ask(client, lesson_id, t=S3B5_START + 2)
    ask(client, lesson_id, t=S3B5_START + 8)
    early, late = (call["prompt"] for call in fake_llm.calls)
    assert f"Plan for the beat before, s3b4: {before}" in early
    assert "Plan for the beat before" not in late


def test_a_failed_answer_ends_the_stream_with_an_error_and_stores_nothing(client, lesson_id, fake_llm, caplog):
    fake_llm.chunks, fake_llm.error = ["I can"], llm.LLMError("refusal", "tutor: the model refused")
    with caplog.at_level(logging.ERROR):
        events = ask(client, lesson_id)
    assert events == [{"type": "delta", "text": "I can"},
                      {"type": "error", "message": "The tutor declined to answer that. Rephrase it and try again."}]
    assert "the model refused" in caplog.text
    assert client.get(f"/api/lessons/{lesson_id}/questions").json() == []


def test_ask_needs_a_ready_lesson_and_a_question(client, lesson_id, fake_llm):
    with closing(db.connect()) as conn:
        store.set_lesson_status(conn, LESSON_ID, "running")
    assert client.post(f"/api/lessons/{lesson_id}/ask", json={"t": 1, "question": "why?"}).status_code == 409
    assert client.post("/api/lessons/nope/ask", json={"t": 1, "question": "why?"}).status_code == 404
    with closing(db.connect()) as conn:
        store.set_lesson_status(conn, LESSON_ID, "ready")
    assert client.post(f"/api/lessons/{lesson_id}/ask", json={"t": 1, "question": "  "}).status_code == 422
    assert client.post(f"/api/lessons/{lesson_id}/ask", json={"t": -1, "question": "why?"}).status_code == 422
    assert fake_llm.calls == []


def test_the_static_block_names_only_what_the_learner_already_learned(client, lesson_id):
    lesson = tutor.Lesson.load(config.LESSONS_DIR / LESSON_ID)
    context = {"builds_on": [
        {"title": "Perpendicular bisectors", "summary": "points equidistant from two points", "stage": "practiced"},
        {"title": "Circumcircles", "summary": "the circle through three points", "stage": "started"}]}
    block = tutor.static_block(tutor.Lesson(**vars(lesson) | {"context": context}))
    assert "The learner already studied: Perpendicular bisectors (points equidistant from two points)" in block
    assert "Circumcircles" not in block
    assert "[2:45 s3b5] " in block and "- c3 at 3:47: " in block
    assert "Colors on screen: yellow = seed points; blue = Voronoi edges; " in block and "grey = scaffolding" in block
    assert block.endswith("- final question, after the video: " + lesson.manifest["final_question"]["question"])


def test_a_v2_plan_is_read_from_its_beat_sentences(client, lesson_id):
    plan_path = config.LESSONS_DIR / LESSON_ID / "plan.json"
    plan = json.loads(plan_path.read_text())
    for scene in plan["scenes"]:
        for beat in scene["beats"]:
            del beat["narration"]
            beat["sentences"] = [f"Beat {beat['id']} starts.", "It ends."]
    plan_path.write_text(json.dumps(plan))
    block = tutor.static_block(tutor.Lesson.load(config.LESSONS_DIR / LESSON_ID))
    assert "[2:45 s3b5] Beat s3b5 starts. It ends." in block


def _feed(lesson, chunks) -> tuple[list[str], tutor.Reply]:
    reply = tutor.Reply(lesson)
    shown = [reply.feed(c) for c in chunks] + [reply.finish()]
    return [s for s in shown if s], reply


def test_the_marker_never_shows_whatever_the_chunk_boundaries(client, lesson_id):
    lesson = tutor.Lesson.load(config.LESSONS_DIR / LESSON_ID)
    raw = "The circle through [A, B, C] holds D.\n\n[[see:s3b5]]\n"
    for i in range(1, len(raw)):
        for j in range(i, len(raw)):
            shown, reply = _feed(lesson, [raw[:i], raw[i:j], raw[j:]])
            assert "".join(shown) == reply.text == "The circle through [A, B, C] holds D.", (i, j)
            assert reply.see_beat == "s3b5"


def test_a_missing_or_unknown_beat_gives_no_replay_and_is_logged(client, lesson_id, caplog):
    lesson = tutor.Lesson.load(config.LESSONS_DIR / LESSON_ID)
    with caplog.at_level(logging.ERROR):
        _, unknown = _feed(lesson, ["It is the circle.\n[[see:s9b9]]"])
        _, none = _feed(lesson, ["It is the circle.\n[[see:none]]"])
        _, missing = _feed(lesson, ["It is the circle."])
    assert [(r.text, r.see_beat) for r in (unknown, none, missing)] == [("It is the circle.", None)] * 3
    assert "names beat 's9b9'" in caplog.text and "without a [[see:...]] marker" in caplog.text
    assert caplog.text.count("ERROR") == 2


def test_transcription_uses_the_lesson_prompt_and_skips_presses_without_speech(client, lesson_id, monkeypatch):
    prompts = []
    real = stt._transcribe
    monkeypatch.setattr(stt, "_transcribe", lambda x, prompt: prompts.append(prompt) or real(x, prompt))

    speech = client.post(f"/api/transcriptions?lesson_id={lesson_id}", content=(SAMPLES / "q3_Karen_noisy.webm").read_bytes(),
                         headers={"Content-Type": "audio/webm;codecs=opus"}).json()
    assert speech["speech"] is True and speech["stt_s"] > 0 and speech["voiced_s"] > 1
    assert "143 degree angles" in speech["text"] and "shared edge" in speech["text"]
    assert prompts == [stt.lesson_prompt(json.loads((FIXTURE / "plan.json").read_text()))]

    noise = client.post("/api/transcriptions", content=(SAMPLES / "edge_room_noise.webm").read_bytes(),
                        headers={"Content-Type": "audio/webm"}).json()
    assert (noise["text"], noise["speech"], noise["stt_s"]) == ("", False, 0.0)
    assert len(prompts) == 1


def test_a_transcription_for_a_lesson_that_is_not_ready_is_refused(client, lesson_id):
    # A retake still queued has no plan.json yet, so there is no vocabulary to prompt with.
    with closing(db.connect()) as conn:
        node = store.get_lesson(conn, U, LESSON_ID)["node_id"]
        (config.LESSONS_DIR / "retake1").mkdir()
        (config.LESSONS_DIR / "retake1" / "context.json").write_text("{}")
        store.create_lesson(conn, U, "retake1", node)
    response = client.post("/api/transcriptions?lesson_id=retake1", content=(SAMPLES / "q3_Karen_noisy.webm").read_bytes(),
                           headers={"Content-Type": "audio/webm;codecs=opus"})
    assert response.status_code == 409 and "queued" in response.json()["detail"]


def test_transcription_rejects_oversized_unreadable_and_empty_recordings(client):
    big = b"\0" * (5 * 1024 * 1024 + 1)
    assert client.post("/api/transcriptions", content=big, headers={"Content-Type": "audio/webm"}).status_code == 413
    chunked = client.post("/api/transcriptions", content=iter([big[:4_000_000], big[4_000_000:]]),
                          headers={"Content-Type": "audio/webm"})
    assert chunked.status_code == 413
    garbage = client.post("/api/transcriptions", content=b"not audio", headers={"Content-Type": "audio/webm"})
    assert garbage.status_code == 422 and "could not read the recording" in garbage.json()["detail"]
    assert client.post("/api/transcriptions", content=b"", headers={"Content-Type": "audio/webm"}).status_code == 422
    assert client.post("/api/transcriptions?lesson_id=nope", content=b"x").status_code == 404
