import asyncio
import json

import pytest
from test_placement_flow import FakeClaude, branch, first_link, locate

from edu import cli, config, db, llm, store
from edu.jobs import JobManager


def run_cli(capsys, *argv):
    with pytest.raises(SystemExit) as exit:
        cli.main(list(argv))
    return exit.value.code, [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_lesson_exits_nonzero_on_failure_and_zero_once_resumed(conn, ai, capsys):
    node = store.create_node(conn, db.LOCAL_USER, "N")
    ai.lesson_error = RuntimeError("boom")
    code, events = run_cli(capsys, "lesson", str(node))
    assert code == 1 and (events[-1]["status"], events[-1]["message"]) == ("error", "RuntimeError: boom")
    ai.lesson_error = None
    code, events = run_cli(capsys, "lesson", str(node))
    assert code == 0 and [e["type"] for e in events] == ["job", "job", "lesson", "lesson", "job"]
    assert events[-1]["result"]["lesson_id"] == events[0]["lesson_id"] and len(events[-1]["result"]["set_ids"]) == 1
    code, events = run_cli(capsys, "lesson", str(node))
    assert code == 0 and events == [{"lesson_id": events[0]["lesson_id"], "status": "ready"}]


def test_lesson_for_a_missing_node_exits_with_a_message(capsys):
    with pytest.raises(SystemExit) as exit:
        cli.main(["lesson", "99"])
    assert exit.value.code == "edu: node 99 not found"


def test_topic_and_lesson_exit_with_a_message_while_another_process_runs_jobs(conn, capsys):
    node = store.create_node(conn, db.LOCAL_USER, "N")
    codes = []

    async def while_the_server_holds_the_lock():
        async with JobManager():  # `edu serve` on the same data dir
            for argv in (["topic", "wine"], ["lesson", str(node)]):
                with pytest.raises(SystemExit) as exit:
                    await asyncio.to_thread(cli.main, argv)
                codes.append(exit.value.code)

    asyncio.run(while_the_server_holds_the_lock())
    assert codes == [f"edu: another edu process is already running jobs on {config.DATA_DIR}"] * 2
    assert conn.execute("SELECT COUNT(*) FROM placements").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM lessons").fetchone()[0] == 0
    assert capsys.readouterr().out == ""


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(llm, "structured", fake.structured)
    return fake


@pytest.fixture
def cooking(conn):
    pid = store.start_placement(conn, db.LOCAL_USER, "topic", "seed")
    return store.apply_ops(conn, db.LOCAL_USER, pid, [
        {"op": "create", "key": "cook", "parent": None, "title": "Cooking"},
        {"op": "create", "key": "sci", "parent": "cook", "title": "Food science"},
        {"op": "create", "key": "maillard", "parent": "sci", "title": "Maillard reaction"},
        {"op": "create", "key": "pe", "parent": None, "title": "Private equity"},
    ])["key_to_id"]


def test_topic_follows_an_auto_committed_placement_through_its_link_pass_and_exits_0(conn, claude, cooking, capsys):
    claude.reply("locate", locate("new_subject", confidence=0.9, title="Wine"))
    claude.reply("generate", branch(None, "Wine", "Wine food science", "Tasting"))
    claude.reply("links", first_link)
    code, events = run_cli(capsys, "topic", "wine")
    assert code == 0
    placement_statuses = [e["status"] for e in events if e["type"] == "placement"]
    assert placement_statuses == ["locating", "located", "generating", "applied", "linked"]
    assert [e["status"] for e in events if e["type"] == "job"][-1] == "done"  # the link pass's job ended last
    pid = events[0]["placement_id"]
    link = conn.execute("SELECT kind FROM links WHERE placement_id = ?", (pid,)).fetchall()
    assert [r["kind"] for r in link] == ["related"]  # the cross-link was stored before the CLI exited
    assert conn.execute("SELECT status FROM placements WHERE id = ?", (pid,)).fetchone()[0] == "applied"


def test_topic_that_waits_for_a_choice_prints_the_card_and_exits_2(claude, cooking, capsys):
    claude.reply("locate", locate("umbrella", None, children=[cooking["cook"]], title="Home skills"))
    with pytest.raises(SystemExit) as exit:
        cli.main(["topic", "home skills"])
    out, err = capsys.readouterr()
    events = [json.loads(line) for line in out.splitlines()]
    assert exit.value.code == 2 and "choose in the web app" in err
    assert events[-1]["status"] == "done" and events[-2]["status"] == "awaiting_choice"
    assert events[-2]["card"]["umbrella"]["moves"][0]["title"] == "Cooking"
    assert claude.prompts("generate") == []


def test_topic_whose_placement_fails_exits_1(claude, cooking, capsys):
    claude.reply("locate", RuntimeError("claude -p exited 1"))
    code, events = run_cli(capsys, "topic", "wine")
    assert code == 1 and [e["status"] for e in events if e["type"] == "placement"] == ["locating", "failed"]
