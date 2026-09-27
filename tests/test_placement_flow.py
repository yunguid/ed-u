"""The placement state machine through the HTTP routes, with edu.llm.structured replaced by scripted replies."""

import asyncio
import logging
import re
from collections import defaultdict

import pytest

from edu import llm, placement, store
from edu.jobs import JobManager

U = 1


class FakeClaude:
    """Scripted replies per call label (a dict, a callable of the prompt, or an exception to raise); `hold[label]`
    makes calls with that label wait for an event."""

    def __init__(self) -> None:
        self.replies: dict[str, list] = defaultdict(list)
        self.calls: list[tuple[str, str]] = []
        self.hold: dict[str, asyncio.Event] = {}

    def reply(self, label: str, *outputs) -> None:
        self.replies[label].extend(outputs)

    def prompts(self, label: str) -> list[str]:
        return [p for lab, p in self.calls if lab == label]

    async def structured(self, *, label, prompt, schema, **_):
        self.calls.append((label, prompt))
        if label in self.hold:
            await self.hold[label].wait()
        out = self.replies[label].pop(0)
        if isinstance(out, Exception):
            raise out
        return schema.model_validate(out(prompt) if callable(out) else out)


@pytest.fixture
def claude(monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(llm, "structured", fake.structured)
    return fake


@pytest.fixture
def lib(conn):
    """Private equity > Leveraged buyouts > LBO model; US personal income taxes > Capital gains;
    Cooking > Baking, Food science > Maillard reaction."""
    pid = store.start_placement(conn, U, "topic", "seed")
    return store.apply_ops(conn, U, pid, [
        {"op": "create", "key": "pe", "parent": None, "title": "Private equity"},
        {"op": "create", "key": "lbo", "parent": "pe", "title": "Leveraged buyouts"},
        {"op": "create", "key": "model", "parent": "lbo", "title": "LBO model"},
        {"op": "create", "key": "tax", "parent": None, "title": "US personal income taxes"},
        {"op": "create", "key": "cg", "parent": "tax", "title": "Capital gains"},
        {"op": "create", "key": "cook", "parent": None, "title": "Cooking", "summary": "cooking food"},
        {"op": "create", "key": "bake", "parent": "cook", "title": "Baking"},
        {"op": "create", "key": "sci", "parent": "cook", "title": "Food science"},
        {"op": "create", "key": "maillard", "parent": "sci", "title": "Maillard reaction"},
    ])["key_to_id"]


def n(i):
    return None if i is None else f"n{i}"


def locate(action, anchor=None, *, children=(), confidence=0.9, alternatives=(), related=(), title="Topic",
           context=""):
    return {"rationale": "the membership test", "topic_title": title, "personal_context": context, "action": action,
            "anchor_id": n(anchor), "umbrella_child_ids": [n(c) for c in children], "scaffold": [],
            "related_ids": [n(r) for r in related], "confidence": confidence,
            "alternatives": [{"action": a, "anchor_id": n(x), "why_not": "less fitting"} for a, x in alternatives]}


def branch(root_parent, *titles, links=()):
    """A root under root_parent (a node id or None), its children, and one grandchild under the first child."""
    root, *kids = titles
    nodes = [{"key": "root", "parent": n(root_parent), "title": root, "summary": "s", "difficulty": 1}]
    nodes += [{"key": f"c{k}", "parent": "root", "title": t, "summary": "s", "difficulty": 2} for k, t in enumerate(kids)]
    nodes.append({"key": "g", "parent": "c0", "title": f"Detail of {kids[0]}", "summary": "s", "difficulty": 3})
    return {"nodes": nodes, "links": [{"src": s, "dst": d, "kind": "related", "why": "w"} for s, d in links]}


def first_link(prompt: str) -> dict:
    """A link-pass reply linking the first new node to the first candidate the prompt offers."""
    new = re.search(r"New branch:\n(n\d+)", prompt)[1]
    cand = re.search(r"Candidates from other subjects:\n(n\d+)", prompt)[1]
    return {"links": [{"src": new, "dst": cand, "kind": "related", "why": "same mechanism"}]}


def bus_events(client) -> list[dict]:
    """Every event published so far."""

    async def collect() -> list[dict]:
        out = []
        events = client.app.state.jobs.bus.subscribe(0)
        try:
            while True:
                out.append((await asyncio.wait_for(anext(events), 0.05))[1])
        except TimeoutError:
            pass
        finally:
            await events.aclose()
        return out

    return client.portal.call(collect)


def placement_events(client, pid) -> list[dict]:
    return [e for e in bus_events(client) if e["type"] == "placement" and e["placement_id"] == pid]


def statuses(client, pid) -> list[str]:
    return [e["status"] for e in placement_events(client, pid)]


def wait_placement(client, wait_job, pid) -> dict:
    """Wait for each job of a placement in turn (the branch job, then the link pass it starts); returns the final
    job event of the last one."""
    jobs, ended, last = client.app.state.jobs, set(), None
    while pending := [j.id for j in jobs.jobs.values() if j.placement_id == pid and j.id not in ended]:
        for job_id in pending:
            ended.add(job_id)
            last = wait_job(job_id)
    return last


def settle(client, pid) -> None:
    """Wait until the tasks of every job of the placement have finished, their done callbacks included."""
    tasks = {j.task for j in client.app.state.jobs.jobs.values() if j.placement_id == pid}

    async def wait() -> None:
        await asyncio.wait(tasks)

    client.portal.call(wait)


def add_topic(client, text):
    body = client.post("/api/topics", json={"text": text}).json()
    return body["placement_id"], body["job_id"]


def titles_under(conn, parent_id):
    return [r[0] for r in conn.execute("SELECT title FROM nodes WHERE parent_id IS ? ORDER BY ord, id", (parent_id,))]


def test_an_umbrella_waits_for_accept_then_generates_moves_applies_and_links(client, conn, claude, lib, wait_job):
    claude.reply("locate", locate("umbrella", None, children=[lib["pe"]], related=[lib["cg"]], title="Finance"))
    pid, job = add_topic(client, "Finance")
    assert wait_job(job)["result"] == {"placement_id": pid, "action": "umbrella", "focus_id": None, "created": [],
                                       "moved": [], "links": [], "rejected": []}
    p = client.get(f"/api/placements/{pid}").json()
    assert p["status"] == "awaiting_choice"
    assert p["card"]["umbrella"] == {"moves": [{"id": lib["pe"], "title": "Private equity", "total": 3}],
                                     "others": [{"id": lib["tax"], "title": "US personal income taxes", "total": 2}]}
    assert titles_under(conn, None) == ["Private equity", "US personal income taxes", "Cooking"]  # nothing yet
    assert claude.prompts("generate") == []

    claude.reply("generate", branch(None, "Finance", "Corporate finance", "Cooking the books"))
    claude.reply("links", first_link)
    job = client.post(f"/api/placements/{pid}/choose",
                      json={"pick": "proposed", "umbrella_child_ids": [lib["pe"], lib["tax"]]}).json()["job_id"]
    assert wait_job(job)["result"]["links"] == []  # the branch job ends at applied; the link pass is the next job
    result = wait_placement(client, wait_job, pid)["result"]
    assert result["action"] == "umbrella" and len(result["created"]) == 4
    assert result["moved"] == [lib["pe"], lib["tax"]] and len(result["links"]) == 1
    assert titles_under(conn, None) == ["Cooking", "Finance"]
    assert titles_under(conn, result["focus_id"]) == ["Corporate finance", "Cooking the books", "Private equity",
                                                      "US personal income taxes"]
    assert "n1 Private equity (2 nodes below); n4 US personal income taxes (1 nodes below)" in claude.prompts(
        "generate")[0]
    link = conn.execute("SELECT placement_id FROM links WHERE id = ?", (result["links"][0],)).fetchone()
    assert link["placement_id"] == pid  # so Undo removes it
    assert statuses(client, pid) == ["locating", "located", "awaiting_choice", "generating", "applied", "linked"]
    # clients refetch the graph when a job ends: the branch job's end comes between applied and linked
    order = [e["status"] for e in bus_events(client) if (e["type"], e.get("job_id")) == ("job", job)
             and e["status"] == "done" or e["type"] == "placement" and e["placement_id"] == pid]
    assert order[-3:] == ["applied", "done", "linked"]
    assert client.get(f"/api/placements/{pid}").json()["status"] == "applied"


def test_a_low_confidence_proposal_waits_and_a_confident_attach_commits_at_once(client, conn, claude, lib, wait_job):
    claude.reply("locate", locate("attach", lib["cook"], confidence=0.55, title="Sourdough"))
    unsure, job = add_topic(client, "Sourdough")
    wait_job(job)
    assert statuses(client, unsure) == ["locating", "located", "awaiting_choice"]

    claude.reply("locate", locate("attach", lib["cook"], confidence=0.7, title="Knife skills"))
    claude.reply("generate", branch(lib["cook"], "Knife skills", "Grips", "Cuts"))
    sure, job = add_topic(client, "Knife skills")
    result = wait_job(job)["result"]
    wait_placement(client, wait_job, sure)
    assert titles_under(conn, lib["cook"]) == ["Baking", "Food science", "Knife skills"]
    assert result["focus_id"] == result["created"][0]
    assert claude.prompts("links") == []  # no other subject shares a word: no link-pass call
    assert statuses(client, sure) == ["locating", "located", "generating", "applied", "linked"]


def test_cancel_stops_a_generation_and_only_a_placement_in_flight_can_be_cancelled(client, conn, claude, lib,
                                                                                    wait_job):
    claude.hold["generate"] = asyncio.Event()
    claude.reply("locate", locate("attach", lib["cook"], title="Knife skills"))
    pid, job = add_topic(client, "Knife skills")
    for _ in range(100):
        if claude.prompts("generate"):
            break
        client.portal.call(asyncio.sleep, 0.01)
    assert client.post(f"/api/placements/{pid}/cancel").json() == {"ok": True}
    assert wait_job(job)["message"] == "cancelled"
    assert client.get(f"/api/placements/{pid}").json()["status"] == "cancelled"
    assert titles_under(conn, lib["cook"]) == ["Baking", "Food science"]
    assert statuses(client, pid)[-1] == "cancelled"
    assert client.post(f"/api/placements/{pid}/cancel").status_code == 409

    claude.reply("locate", locate("umbrella", None, children=[lib["pe"]], title="Finance"))
    waiting, job = add_topic(client, "Finance")
    wait_job(job)
    assert client.post(f"/api/placements/{waiting}/cancel").json() == {"ok": True}
    assert client.post(f"/api/placements/{waiting}/choose", json={"pick": "proposed"}).status_code == 409


def test_undo_is_refused_once_a_created_node_has_a_lesson(client, conn, claude, lib, wait_job):
    claude.reply("locate", locate("attach", lib["cook"], title="Knife skills"))
    claude.reply("generate", branch(lib["cook"], "Knife skills", "Grips", "Cuts"))
    pid, job = add_topic(client, "Knife skills")
    created = wait_placement(client, wait_job, pid)["result"]["created"]

    def undoable() -> bool:
        return {p["id"]: p["undoable"] for p in client.get("/api/placements").json()}[pid]

    assert undoable() is True
    store.create_lesson(conn, U, "a1b2c3d4e5f6", created[-1])
    assert undoable() is False  # Recent additions hides its Undo
    response = client.post(f"/api/placements/{pid}/undo")
    assert response.status_code == 409 and "has lessons or practice" in response.json()["detail"]
    assert client.get(f"/api/placements/{pid}").json()["status"] == "applied"


def test_undo_during_the_link_pass_removes_the_branch_and_stops_the_pass(client, conn, claude, lib, wait_job,
                                                                           caplog):
    claude.hold["links"] = asyncio.Event()
    claude.reply("locate", locate("new_subject", title="Wine"))
    claude.reply("generate", branch(None, "Wine", "Winemaking", "Cooking with wine"))
    pid, job = add_topic(client, "Wine")
    for _ in range(100):
        if claude.prompts("links"):
            break
        client.portal.call(asyncio.sleep, 0.01)
    with caplog.at_level(logging.ERROR, logger="edu.placement"):
        assert client.post(f"/api/placements/{pid}/undo").json() == {"ok": True}
        assert wait_job(job)["status"] == "done"
        assert wait_placement(client, wait_job, pid)["message"] == "cancelled"
        settle(client, pid)
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []  # undone: nothing was lost
    assert titles_under(conn, None) == ["Private equity", "US personal income taxes", "Cooking"]
    assert statuses(client, pid)[-2:] == ["applied", "undone"]


def test_after_undo_an_alternative_can_be_chosen_and_is_generated_there(client, conn, claude, lib, wait_job):
    claude.reply("locate", locate("attach", lib["cook"], alternatives=[("attach", lib["sci"])], title="Sous vide"))
    claude.reply("generate", branch(lib["cook"], "Sous vide", "Water baths", "Temperatures"))
    pid, job = add_topic(client, "Sous vide")
    wait_placement(client, wait_job, pid)
    assert client.post(f"/api/placements/{pid}/choose", json={"pick": 0}).status_code == 409  # applied: undo first
    assert client.post(f"/api/placements/{pid}/cancel").status_code == 409  # applied: only Undo reverses it
    assert client.post(f"/api/placements/{pid}/undo").json() == {"ok": True}
    assert titles_under(conn, lib["cook"]) == ["Baking", "Food science"]
    assert client.post(f"/api/placements/{pid}/choose", json={"pick": 3}).status_code == 422

    claude.reply("generate", branch(lib["sci"], "Sous vide", "Water baths", "Temperatures"))
    client.post(f"/api/placements/{pid}/choose", json={"pick": 0})
    wait_placement(client, wait_job, pid)
    assert f"The topic's root node goes under n{lib['sci']} (Cooking > Food science)" in claude.prompts("generate")[1]
    assert titles_under(conn, lib["sci"]) == ["Maillard reaction", "Sous vide"]
    p = client.get(f"/api/placements/{pid}").json()
    assert (p["status"], p["decision"]["chosen"], p["card"]["anchor"][-1]["title"]) == ("applied", 0, "Food science")
    assert statuses(client, pid)[-4:] == ["undone", "generating", "applied", "linked"]


def test_picking_another_place_while_generating_cancels_that_generation_and_regenerates(client, conn, claude, lib,
                                                                                         wait_job):
    claude.hold["generate"] = asyncio.Event()
    claude.reply("locate", locate("attach", lib["cook"], alternatives=[("attach", lib["sci"])], title="Sous vide"))
    claude.reply("generate", branch(lib["cook"], "Sous vide", "Wrong place", "Wrong"),
                 branch(lib["sci"], "Sous vide", "Water baths", "Temperatures"))
    pid, first = add_topic(client, "Sous vide")
    for _ in range(100):
        if claude.prompts("generate"):
            break
        client.portal.call(asyncio.sleep, 0.01)
    second = client.post(f"/api/placements/{pid}/choose", json={"pick": 0}).json()["job_id"]
    assert wait_job(first)["message"] == "cancelled"
    claude.replies["generate"].pop(0)  # the cancelled call never took its reply
    client.portal.call(claude.hold["generate"].set)
    wait_placement(client, wait_job, pid)
    assert titles_under(conn, lib["sci"]) == ["Maillard reaction", "Sous vide"]
    assert titles_under(conn, lib["cook"]) == ["Baking", "Food science"]


def test_exists_flies_to_a_deep_node_but_a_shallow_one_is_deepened(client, conn, claude, lib, wait_job):
    claude.reply("locate", locate("exists", lib["pe"], title="Private equity"))
    pid, job = add_topic(client, "Private equity basics")
    result = wait_job(job)["result"]
    assert (result["action"], result["focus_id"], result["created"]) == ("exists", lib["pe"], [])
    hints = claude.prompts("locate")[0].split("<request>")[0]
    assert f"Nodes whose normalized title equals the request: n{lib['pe']} (Private equity)\n" in hints
    assert f"Lexical matches (computed by code from shared words; may be noise, and they miss synonyms):\n" \
           f"- n{lib['pe']}: Private equity\n" in hints
    assert claude.prompts("generate") == []

    claude.reply("locate", locate("exists", lib["sci"], title="Kitchen chemistry"))
    claude.reply("generate", {"nodes": [
        {"key": "acids", "parent": n(lib["sci"]), "title": "Acids and bases", "summary": "s", "difficulty": 2},
        {"key": "ph", "parent": "acids", "title": "pH in the kitchen", "summary": "s", "difficulty": 2}], "links": []})
    pid, job = add_topic(client, "Kitchen chemistry")
    result = wait_placement(client, wait_job, pid)["result"]
    assert result["action"] == "deepen" and result["focus_id"] == lib["sci"]
    assert f"Deepen the existing node n{lib['sci']} (Cooking > Food science)" in claude.prompts("generate")[0]
    decision = client.get(f"/api/placements/{pid}").json()["decision"]
    assert decision["raw_action"] == "exists" and decision["policy"][0].startswith("exists -> deepen")


def test_an_empty_expand_marks_the_node_done_and_a_second_click_joins_the_running_expand(client, conn, claude, lib,
                                                                                          wait_job):
    claude.hold["generate"] = asyncio.Event()
    claude.reply("generate", {"nodes": [], "links": []})
    first = client.post(f"/api/nodes/{lib['maillard']}/expand", json={}).json()
    assert client.post(f"/api/nodes/{lib['maillard']}/expand").json() == first
    client.portal.call(claude.hold["generate"].set)
    result = wait_job(first["job_id"])["result"]
    assert (result["action"], result["created"]) == ("deepen", [])
    assert "The learner clicked Expand on the node below" in claude.prompts("generate")[0]
    node = client.get(f"/api/nodes/{lib['maillard']}").json()
    assert node["expandable"] is False
    assert statuses(client, first["placement_id"])[-1] == "applied"  # nothing created: no link pass
    assert [j.id for j in client.app.state.jobs.jobs.values()] == [first["job_id"]]
    assert client.post("/api/nodes/999/expand").status_code == 404


def test_invalid_output_gets_one_fix_up_and_then_a_repair_logged_at_error(client, conn, claude, lib, wait_job,
                                                                          caplog):
    claude.reply("locate", locate("attach", 999, title="Sourdough"))
    claude.reply("locate_fix", locate("attach", lib["bake"], title="Sourdough"))
    duplicate = branch(lib["bake"], "Sourdough", "Maillard reaction", "Starters")
    claude.reply("generate", duplicate)
    claude.reply("generate_fix", duplicate)
    pid, job = add_topic(client, "Sourdough")
    with caplog.at_level(logging.ERROR, logger="edu.placement"):
        result = wait_placement(client, wait_job, pid)["result"]
    assert "anchor_id 'n999' is not a node id in the outline" in claude.prompts("locate_fix")[0]
    assert "duplicates existing" in claude.prompts("generate_fix")[0]
    assert "Maillard reaction (Sourdough)" in titles_under(conn, result["focus_id"])
    assert any("renamed duplicate 'Maillard reaction'" in r.getMessage() for r in caplog.records)


def test_a_failed_link_pass_keeps_the_branch_and_says_so(client, conn, claude, lib, wait_job, caplog):
    claude.reply("locate", locate("new_subject", title="Wine"))
    claude.reply("generate", branch(None, "Wine", "Winemaking", "Cooking with wine"))
    claude.reply("links", llm.LLMError("timeout", "links: no result within 600 s"))
    pid, job = add_topic(client, "Wine")
    with caplog.at_level(logging.ERROR, logger="edu.placement"):
        assert wait_placement(client, wait_job, pid)["status"] == "done"
    assert client.get(f"/api/placements/{pid}").json()["status"] == "applied"
    assert "Wine" in titles_under(conn, None)
    last = placement_events(client, pid)[-1]
    assert last["status"] == "linked" and "the link pass failed" in last["message"]
    assert any("cross-link pass failed" in r.getMessage() for r in caplog.records)


def test_a_failed_locate_fails_the_placement(client, claude, lib, wait_job):
    claude.reply("locate", llm.LLMError("cli_error", "locate: claude exited 1"))
    pid, job = add_topic(client, "Wine")
    assert wait_job(job)["status"] == "error"
    p = client.get(f"/api/placements/{pid}").json()
    assert p["status"] == "failed" and "claude exited 1" in p["error"]
    assert statuses(client, pid) == ["locating", "failed"]


def test_a_node_at_the_deepest_level_cannot_be_expanded(client, conn, claude):
    pid = store.start_placement(conn, U, "topic", "chain")
    ops = [{"op": "create", "key": "k0", "parent": None, "title": "Level 0"}]
    ops += [{"op": "create", "key": f"k{i}", "parent": f"k{i - 1}", "title": f"Level {i}"} for i in range(1, 8)]
    k = store.apply_ops(conn, U, pid, ops)["key_to_id"]
    refused = client.post(f"/api/nodes/{k['k7']}/expand")
    assert refused.status_code == 409 and "deepest level (7)" in refused.json()["detail"]
    assert claude.calls == [] and len(store.list_placements(conn, U)) == 1


def test_placement_routes_refuse_what_does_not_fit(client, claude, lib, wait_job):
    claude.reply("locate", locate("umbrella", None, children=[lib["pe"]], title="Finance"))
    pid, job = add_topic(client, "Finance")
    wait_job(job)
    wrong = client.post(f"/api/placements/{pid}/choose", json={"pick": "proposed", "umbrella_child_ids": [lib["lbo"]]})
    assert wrong.status_code == 422 and "not the anchor null" in wrong.json()["detail"]
    assert client.post(f"/api/placements/{pid}/undo").status_code == 409
    assert client.get("/api/placements/999").status_code == 404
    assert client.post("/api/topics", json={"text": "  "}).status_code == 422
    listed = client.get("/api/placements", params={"limit": 1}).json()
    assert [(p["id"], p["status"], p["decision"]["action"]) for p in listed] == [(pid, "awaiting_choice", "umbrella")]


def test_the_brief_carries_the_request_and_every_learner_context_and_an_edited_context_is_stored(client, conn, claude,
                                                                                                 lib, wait_job):
    client.patch(f"/api/nodes/{lib['cook']}", json={"learner_context": "cooks for a family of five"})
    claude.reply("locate", locate("attach", lib["cook"], confidence=0.5, title="Knife skills",
                                  context="owns a Japanese gyuto"))
    pid, job = add_topic(client, "Knife skills for my Japanese gyuto")
    wait_job(job)
    card = client.get(f"/api/placements/{pid}").json()["card"]
    assert (card["personal_context"], card["inherited_context"]) == ("owns a Japanese gyuto",
                                                                     ["cooks for a family of five"])

    claude.reply("generate", branch(lib["cook"], "Knife skills", "Grips", "Cuts"))
    client.post(f"/api/placements/{pid}/choose", json={"pick": "proposed", "learner_context": " owns a Shun gyuto "})
    result = wait_placement(client, wait_job, pid)["result"]
    brief = claude.prompts("generate")[0]
    assert "The learner's request: <request>Knife skills for my Japanese gyuto</request>" in brief
    assert "Learner context: cooks for a family of five; owns a Shun gyuto" in brief
    assert client.get(f"/api/nodes/{result['focus_id']}").json()["learner_context"] == "owns a Shun gyuto"
    assert client.get(f"/api/placements/{pid}").json()["decision"]["personal_context"] == "owns a Shun gyuto"


def test_an_expand_started_while_a_topic_is_placed_is_a_placement_of_its_own(client, claude, lib, wait_job):
    claude.hold["locate"] = asyncio.Event()
    claude.reply("locate", locate("umbrella", None, children=[lib["pe"]], title="Finance"))
    claude.reply("generate", {"nodes": [], "links": []})
    topic, topic_job = add_topic(client, "Finance")
    expand = client.post(f"/api/nodes/{lib['maillard']}/expand").json()
    assert expand["placement_id"] != topic and expand["job_id"] != topic_job
    client.portal.call(claude.hold["locate"].set)
    wait_job(topic_job)
    wait_job(expand["job_id"])
    p = client.get(f"/api/placements/{expand['placement_id']}").json()
    assert (p["kind"], p["anchor_id"], p["status"]) == ("expand", lib["maillard"], "applied")


def test_a_pick_is_checked_again_when_its_generation_gets_the_slot(client, conn, claude, lib, wait_job):
    claude.reply("locate", locate("umbrella", None, children=[lib["pe"]], title="Finance"))
    finance, job = add_topic(client, "Finance")
    wait_job(job)
    claude.hold["generate"] = asyncio.Event()
    claude.reply("generate", {"nodes": [], "links": []})  # an expand that holds the structure slot meanwhile
    busy = client.post(f"/api/nodes/{lib['maillard']}/expand").json()
    for _ in range(100):
        if claude.prompts("generate"):
            break
        client.portal.call(asyncio.sleep, 0.01)
    queued = client.post(f"/api/placements/{finance}/choose", json={"pick": "proposed"}).json()["job_id"]
    # the subject the umbrella would adopt is no longer top-level when the pick's turn comes
    assert client.patch(f"/api/nodes/{lib['pe']}", json={"parent_id": lib["cook"]}).status_code == 200
    client.portal.call(claude.hold["generate"].set)
    wait_job(busy["job_id"])
    assert wait_job(queued)["status"] == "error"
    p = client.get(f"/api/placements/{finance}").json()
    assert p["status"] == "failed" and "the chosen place is not valid in the library now" in p["error"]
    assert len(claude.prompts("generate")) == 1  # the expand's: the stale pick never reached Claude


def test_the_link_pass_keeps_only_links_between_the_new_branch_and_other_subjects(client, conn, claude, lib,
                                                                                  wait_job):
    claude.reply("locate", locate("new_subject", title="Wine"))
    claude.reply("generate", branch(None, "Wine", "Winemaking", "Cooking with wine"))
    old = {"src": n(lib["cook"]), "dst": n(lib["pe"]), "kind": "related", "why": "both were there before"}
    claude.reply("links", lambda prompt: {"links": [*first_link(prompt)["links"], old]})
    pid, _ = add_topic(client, "Wine")
    result = wait_placement(client, wait_job, pid)["result"]
    assert len(result["links"]) == 1
    assert [(r["src"], r["dst"], r["reason"]) for r in result["rejected"]] == [
        (n(lib["cook"]), n(lib["pe"]), "needs one new node and one existing node")]
    assert conn.execute("SELECT COUNT(*) FROM links WHERE placement_id = ?", (pid,)).fetchone()[0] == 1


async def _until(check, what: str) -> None:
    for _ in range(500):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


def placement_errors(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "edu.placement" and r.levelno >= logging.ERROR]


def test_a_link_pass_cut_off_by_a_shutdown_is_logged_as_an_error(conn, claude, lib, caplog):
    claude.hold["links"] = asyncio.Event()
    claude.reply("locate", locate("new_subject", title="Wine"))
    claude.reply("generate", branch(None, "Wine", "Winemaking", "Cooking with wine"))

    async def run() -> int:
        async with JobManager() as jobs:
            pid, _ = placement.start_topic(jobs, U, "Wine")
            await _until(lambda: claude.prompts("links"), "the link pass")
        return pid

    with caplog.at_level(logging.ERROR):
        pid = asyncio.run(run())
    assert store.list_placements(conn, U, 1)[0]["status"] == "applied"
    assert placement_errors(caplog) == [f"placement {pid}: the cross-link pass was cancelled before it finished; the "
                                        "branch stays without cross-links to other subjects"]


def test_a_link_pass_still_queued_at_shutdown_is_logged_as_an_error(conn, claude, lib, caplog):
    claude.hold["links"] = asyncio.Event()
    claude.reply("locate", locate("new_subject", title="Wine"), locate("new_subject", title="Beer"))
    claude.reply("generate", branch(None, "Wine", "Winemaking", "Cooking with wine"),
                 branch(None, "Beer", "Brewing", "Cooking with beer"))

    async def run() -> tuple[int, int]:
        async with JobManager() as jobs:
            wine, _ = placement.start_topic(jobs, U, "Wine")
            await _until(lambda: claude.prompts("links"), "Wine's link pass")
            beer, _ = placement.start_topic(jobs, U, "Beer")  # its link pass queues behind Wine's in the links slot
            await _until(lambda: sum(j.placement_id == beer for j in jobs.jobs.values()) == 2, "Beer's link pass")
        return wine, beer

    with caplog.at_level(logging.ERROR):
        wine, beer = asyncio.run(run())
    assert len(claude.prompts("links")) == 1  # Beer's pass never started
    assert sorted(placement_errors(caplog)) == [
        f"placement {p}: the cross-link pass was cancelled before it finished; the branch stays without cross-links "
        "to other subjects" for p in (wine, beer)]


def test_a_link_pass_does_not_wait_for_a_placement_queued_during_its_generate(client, claude, lib, wait_job):
    claude.hold["generate"] = asyncio.Event()
    claude.reply("locate", locate("new_subject", title="Wine"))
    claude.reply("generate", branch(None, "Wine", "Winemaking", "Cooking with wine"))
    claude.reply("links", first_link)
    wine, _ = add_topic(client, "Wine")
    for _ in range(100):
        if claude.prompts("generate"):
            break
        client.portal.call(asyncio.sleep, 0.01)
    claude.hold["locate"] = asyncio.Event()  # Beer holds the structure slot from its locate on, like a slow call
    beer, _ = add_topic(client, "Beer")  # queued in the structure slot behind Wine's branch
    client.portal.call(claude.hold["generate"].set)
    wait_placement(client, wait_job, wine)
    assert statuses(client, wine)[-2:] == ["applied", "linked"] and statuses(client, beer) == ["locating"]
    assert len(claude.prompts("locate")) == 2  # Beer's locate was running while Wine's links were written
