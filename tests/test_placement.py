"""Placement without Claude: title normalization, retrieval, policies, subtree validation into store ops, and a
replay of the recorded Finance umbrella (docs/v2/placement/runs/eval) through build_ops + store.apply_ops."""

import json
from pathlib import Path

import pytest

from edu import store
from edu.library import BM25, Library, Link, Node, check_tree, title_key
from edu.placement import Choice, Decision, GenLink, GenNode, Subtree, apply_policies, build_ops, check_decision

U = 1
RUNS = Path(__file__).resolve().parents[1] / "docs" / "v2" / "placement" / "runs"


def node(key, parent, title, difficulty=2):
    return GenNode(key=key, parent=parent, title=title, summary=f"about {title}", difficulty=difficulty)


def place(action, anchor=None, **kw):
    return Decision(action=action, anchor_id=anchor, topic_title=kw.pop("topic_title", "t"), **kw)


@pytest.fixture
def small(conn):
    """Private equity > Leveraged buyouts > LBO model; US personal income taxes > Capital gains; Cooking > Baking."""
    pid = store.start_placement(conn, U, "topic", "seed")
    k = store.apply_ops(conn, U, pid, [
        {"op": "create", "key": "pe", "parent": None, "title": "Private equity"},
        {"op": "create", "key": "lbo", "parent": "pe", "title": "Leveraged buyouts"},
        {"op": "create", "key": "model", "parent": "lbo", "title": "LBO model"},
        {"op": "create", "key": "tax", "parent": None, "title": "US personal income taxes"},
        {"op": "create", "key": "cg", "parent": "tax", "title": "Capital gains"},
        {"op": "create", "key": "cook", "parent": None, "title": "Cooking"},
        {"op": "create", "key": "bake", "parent": "cook", "title": "Baking"},
    ])["key_to_id"]
    return k


def ref(i):
    return f"n{i}"


def test_titles_normalize_order_insensitively_without_filler_words():
    assert title_key("Private equity basics") == title_key("Private Equity")
    assert title_key("Capital gains taxes") == title_key("Taxes on capital gains")
    assert title_key("LBO modeling in depth") == title_key("LBO model")
    assert title_key("Baking") != title_key("Cooking")
    # stopwords whose stem is not itself listed ("essentials" -> "essential", "versus" -> "versu")
    assert title_key("Wine Essentials") == title_key("Wine")
    assert title_key("Stocks versus bonds") == title_key("Stocks vs bonds")
    assert title_key("Essential amino acids") != title_key("Amino acids")
    assert title_key("Chess openings deep dives") == title_key("Chess openings")  # "dives" is filler by its stem


def test_bm25_counts_where_a_node_sits(conn):
    pid = store.start_placement(conn, U, "topic", "seed")
    k = store.apply_ops(conn, U, pid, [
        {"op": "create", "key": "pe", "parent": None, "title": "Private equity"},
        {"op": "create", "key": "pe-returns", "parent": "pe", "title": "Returns"},
        {"op": "create", "key": "shop", "parent": None, "title": "Retail stores"},
        {"op": "create", "key": "shop-returns", "parent": "shop", "title": "Returns"},
    ])["key_to_id"]
    scores = BM25(Library.load(conn, U)).scores("Private equity returns")
    assert scores[k["pe-returns"]] > scores[k["shop-returns"]]


def test_bm25_ranks_the_leaf_that_shares_the_words_first(conn, small):
    lib = Library.load(conn, U)
    scores = BM25(lib).scores("How capital gains are taxed")
    assert max(scores, key=scores.get) == small["cg"]
    assert small["tax"] not in scores  # the light stemmer keeps "taxes" (taxe) apart from "taxed" (tax)
    assert small["cook"] not in scores


def test_the_outline_names_nodes_by_id_with_subject_summaries_and_stored_context(conn):
    pid = store.start_placement(conn, U, "topic", "3D printing")
    k = store.apply_ops(conn, U, pid, [
        {"op": "create", "key": "p", "parent": None, "title": "3D printing", "summary": "Making objects layer by layer.",
         "learner_context": "owns a Bambu Lab printer"},
        {"op": "create", "key": "f", "parent": "p", "title": "Filaments", "summary": "not shown below level 0"},
        {"op": "create", "key": "pla", "parent": "f", "title": "PLA", "learner_context": "prints toys"},
    ])["key_to_id"]
    assert Library.load(conn, U).outline().splitlines() == [
        f"n{k['p']} 3D printing -- Making objects layer by layer. [learner context: owns a Bambu Lab printer]",
        f"  n{k['f']} Filaments",
        f"    n{k['pla']} PLA [learner context: prints toys]",
    ]


def test_check_tree_reports_each_broken_invariant():
    chain = [Node(f"k{i}", f"k{i - 1}" if i else None, f"Level {i}") for i in range(9)]  # levels 0..8
    lib = Library([*chain, Node("orphan", "gone", "Orphan"), Node("a", "b", "A"), Node("b", "a", "B")],
                  [Link("k1", "k3", "builds_on"), Link("k3", "k1", "builds_on"), Link("k2", "nowhere", "related")])
    assert sorted(check_tree(lib)) == sorted([
        "k8: depth 8 exceeds 7", "orphan: parent gone missing", "a: parent cycle", "b: parent cycle",
        "link k2->nowhere: endpoint missing", "builds_on links contain a cycle"])
    assert check_tree(Library(chain[:8], [Link("k1", "k3", "builds_on")])) == []


def test_an_umbrella_moves_subjects_under_its_root_rejects_ancestor_links_and_undoes(conn, small):
    lib = Library.load(conn, U)
    d = place("umbrella", None, umbrella_child_ids=[small["pe"], small["tax"]], topic_title="Finance")
    st = Subtree(
        nodes=[node("finance", None, "Finance"), node("corp", "finance", "Corporate finance"),
               node("npv", "corp", "Net present value")],
        links=[GenLink(src="npv", dst=ref(small["lbo"]), kind="related", why="x"),
               GenLink(src="npv", dst="finance", kind="related", why="an ancestor: must be rejected")],
    )
    _, problems = build_ops(lib, d, st)
    assert problems == ["link npv->finance: one end is an ancestor of the other (the tree already says so)"]
    st.links.pop()
    ops, problems = build_ops(lib, d, st)
    assert problems == []
    before = store.snapshot(conn, U)
    pid = store.start_placement(conn, U, "topic", "Finance")
    store.apply_ops(conn, U, pid, ops)
    assert Library.load(conn, U).path_str(small["cg"]) == "Finance > US personal income taxes > Capital gains"
    store.undo_placement(conn, U, pid)
    assert store.snapshot(conn, U) == before


def test_duplicates_anywhere_in_the_library_and_branches_deeper_than_three_levels_are_problems(conn, small):
    lib = Library.load(conn, U)
    d = place("attach", small["cook"], topic_title="Sourdough")
    st = Subtree(nodes=[node("sd", ref(small["cook"]), "Sourdough bread"), node("b", "sd", "Baking basics"),
                        node("c", "b", "Starter"), node("e", "c", "Too deep")], links=[])
    _, problems = build_ops(lib, d, st)
    assert any("duplicates existing" in p and "'Baking basics'" in p for p in problems)
    assert any(p.startswith("e: level 4 of the branch") for p in problems)


def test_new_keys_are_unique_fresh_slugs_and_new_titles_differ_from_each_other_and_their_parent(conn, small):
    lib = Library.load(conn, U)
    wine = place("new_subject", topic_title="Wine")

    def problems(*nodes):
        return build_ops(lib, wine, Subtree(nodes=[node("wine", None, "Wine"), *nodes], links=[]))[1]

    assert "duplicate key 'g'" in problems(node("g", "wine", "Grapes"), node("g", "wine", "Winemaking"))
    assert "key 'n7' uses the n<digits> form reserved for existing nodes" in problems(node("n7", "wine", "Grapes"))
    assert "b 'Styles of wine' duplicates new node a" in problems(node("a", "wine", "Wine styles"),
                                                                   node("b", "wine", "Styles of wine"))
    # a child that restates its parent's name ("Chess Fundamentals" under "Chess") normalizes to the parent's title
    assert "e 'Wine Essentials' duplicates new node wine" in problems(node("e", "wine", "Wine Essentials"))
    deepen = place("deepen", small["cook"], topic_title="Cooking")
    assert build_ops(lib, deepen, Subtree(nodes=[node("e", ref(small["cook"]), "Cooking Essentials")], links=[]))[1] == [
        f"e 'Cooking Essentials' duplicates existing n{small['cook']} 'Cooking' (Cooking): link to it, drop it, or "
        "qualify the title"]


def test_links_need_a_new_end_and_builds_on_stays_acyclic(conn, small):
    lib = Library.load(conn, U)
    wine = place("new_subject", topic_title="Wine")
    kids = [node("wine", None, "Wine"), node("a", "wine", "Grapes"), node("b", "wine", "Winemaking"),
            node("c", "wine", "Tasting")]
    old = GenLink(src=ref(small["cook"]), dst=ref(small["pe"]), kind="related", why="both existing")
    assert build_ops(lib, wine, Subtree(nodes=kids, links=[old]))[1] == [
        f"link n{small['cook']}->n{small['pe']}: neither end is a new node"]
    cycle = [GenLink(src=s, dst=d, kind="builds_on", why="w") for s, d in (("a", "b"), ("b", "c"), ("c", "a"))]
    assert build_ops(lib, wine, Subtree(nodes=kids, links=cycle))[1] == ["builds_on links contain a cycle"]
    assert build_ops(lib, wine, Subtree(nodes=kids, links=cycle[:2]))[1] == []


def test_a_deepen_adds_at_most_two_levels_and_only_beneath_its_node(conn, small):
    lib = Library.load(conn, U)
    d = place("deepen", small["lbo"], topic_title="LBO modeling")
    st = Subtree(nodes=[node("ds", ref(small["lbo"]), "Debt schedule"), node("cs", "ds", "Cash sweep"),
                        node("x", "cs", "Sweep percentage"), node("bad", ref(small["cook"]), "Elsewhere")], links=[])
    _, problems = build_ops(lib, d, st)
    assert f"x: 3 levels below n{small['lbo']}; a deepen adds at most 2 levels" in problems
    assert any(p.startswith("bad: parent") for p in problems)
    # under an existing grandchild, one more level is already the second one
    st = Subtree(nodes=[node("ds", ref(small["model"]), "Debt schedule"), node("cs", "ds", "Cash sweep")], links=[])
    _, problems = build_ops(lib, d, st)
    assert problems == [f"cs: 3 levels below n{small['lbo']}; a deepen adds at most 2 levels"]


def test_nothing_goes_below_level_seven(conn):
    pid = store.start_placement(conn, U, "topic", "chain")
    ops = [{"op": "create", "key": "k0", "parent": None, "title": "Level 0"}]
    ops += [{"op": "create", "key": f"k{i}", "parent": f"k{i - 1}", "title": f"Level {i}"} for i in range(1, 8)]
    k = store.apply_ops(conn, U, pid, ops)["key_to_id"]
    lib = Library.load(conn, U)
    assert check_decision(lib, place("attach", k["k5"])) == [
        f"attaching a 3-level branch under n{k['k5']} would exceed depth 7"]
    assert check_decision(lib, place("attach", k["k4"])) == []
    deepen = place("deepen", k["k6"])
    assert check_decision(lib, deepen) == []
    two_levels = Subtree(nodes=[node("a", ref(k["k6"]), "Deeper"), node("b", "a", "Deepest")], links=[])
    assert build_ops(lib, deepen, two_levels)[1] == ["b: absolute depth 8 exceeds 7"]
    assert check_decision(lib, place("deepen", k["k7"])) == [
        f"n{k['k7']} is at the deepest level (7); nothing can go beneath it"]


def test_umbrella_children_must_share_the_anchor(conn, small):
    lib = Library.load(conn, U)
    assert check_decision(lib, place("umbrella", None, umbrella_child_ids=[small["pe"], small["lbo"]])) == [
        f"umbrella child n{small['lbo']} has parent n{small['pe']}, not the anchor null"]


def test_an_umbrella_may_not_push_a_moved_subject_below_level_seven(conn):
    pid = store.start_placement(conn, U, "topic", "chains")
    ops = []
    for chain, levels in (("a", 8), ("b", 7)):  # a: levels 0..7 (full); b: levels 0..6
        ops += [{"op": "create", "key": f"{chain}{i}", "parent": f"{chain}{i - 1}" if i else None,
                 "title": f"Chain {chain} level {i}"} for i in range(levels)]
    k = store.apply_ops(conn, U, pid, ops)["key_to_id"]
    lib = Library.load(conn, U)
    assert check_decision(lib, place("umbrella", None, umbrella_child_ids=[k["b0"]])) == []
    assert check_decision(lib, place("umbrella", None, umbrella_child_ids=[k["a0"], k["b0"]])) == [
        f"moving n{k['a0']} under a new umbrella would push its subtree past depth 7"]


def test_a_scaffold_has_at_most_two_levels_and_alternatives_name_real_places(conn, small):
    lib = Library.load(conn, U)
    assert check_decision(lib, place("new_subject", scaffold=["Science", "Biology", "Plant biology"])) == [
        "scaffold has 3 entries; at most 2"]
    d = place("attach", small["cook"], alternatives=[Choice(action="attach", anchor_id=None, why_not="w"),
                                                     Choice(action="new_subject", anchor_id=small["pe"], why_not="w"),
                                                     Choice(action="deepen", anchor_id=small["bake"], why_not="w")])
    assert check_decision(lib, d) == ["alternative 0 (attach) needs anchor_id of an existing node",
                                      "alternative 1 (new_subject) must have anchor_id null"]


def test_new_nodes_get_fresh_ids_and_undone_ids_are_never_reused(conn):
    d = place("new_subject")
    lib = Library.load(conn, U)
    alpha, _ = build_ops(lib, d, Subtree(nodes=[node("a", None, "Alpha")], links=[]))
    first = store.apply_ops(conn, U, store.start_placement(conn, U, "topic", "A"), alpha)["created"]
    beta, _ = build_ops(Library.load(conn, U), d, Subtree(nodes=[node("b", None, "Beta")], links=[]))
    second = store.start_placement(conn, U, "topic", "B")
    undone = store.apply_ops(conn, U, second, beta)["created"]
    store.undo_placement(conn, U, second)
    again = store.apply_ops(conn, U, store.start_placement(conn, U, "topic", "B"), beta)["created"]
    assert undone[0] > first[0] and again[0] > undone[0]


def test_a_scaffold_creates_the_ancestors_and_the_context_goes_on_the_topic_root(conn):
    d = place("new_subject", scaffold=["Biology", "Plant biology"], topic_title="Photosynthesis",
              personal_context="studying for the AP exam")
    lib = Library.load(conn, U)
    st = Subtree(nodes=[node("ps", None, "Photosynthesis"), node("lr", "ps", "Light reactions"),
                        node("cc", "ps", "Calvin cycle")], links=[])
    ops, problems = build_ops(lib, d, st)
    assert problems == []
    k = store.apply_ops(conn, U, store.start_placement(conn, U, "topic", "Photosynthesis"), ops)["key_to_id"]
    after = Library.load(conn, U)
    assert after.path_str(k["lr"]) == "Biology > Plant biology > Photosynthesis > Light reactions"
    assert {i: n.context for i, n in after.nodes.items() if n.context} == {k["ps"]: "studying for the AP exam"}
    # a scaffold that already exists should have been an attach
    assert check_decision(after, place("new_subject", scaffold=["Biology"])) == [
        f"scaffold 'Biology' already exists as n{k['scaffold:1']} (Biology): attach under it instead"]


def test_policies_turn_a_shallow_exists_into_deepen_and_drop_context_already_stored(conn):
    pid = store.start_placement(conn, U, "topic", "music")
    k = store.apply_ops(conn, U, pid, [
        {"op": "create", "key": "mt", "parent": None, "title": "Music theory",
         "learner_context": "Wants to learn music theory as applied to the guitar"},
        {"op": "create", "key": "h", "parent": "mt", "title": "Harmony"},
        {"op": "create", "key": "c", "parent": "h", "title": "Chords"},
    ])["key_to_id"]
    lib = Library.load(conn, U)
    d = place("attach", k["mt"], personal_context="Learning music theory as applied to the guitar")
    assert apply_policies(lib, d) == [
        "dropped personal_context 'Learning music theory as applied to the guitar': already stored on an ancestor"]
    assert d.personal_context == ""
    d = place("attach", k["mt"], personal_context="I play in a jazz trio")
    assert apply_policies(lib, d) == [] and d.personal_context == "I play in a jazz trio"
    shallow = place("exists", k["h"])
    assert apply_policies(lib, shallow)[0].startswith("exists -> deepen: Music theory > Harmony has only 1 level")
    assert shallow.action == "deepen"
    deep = place("exists", k["mt"])
    assert apply_policies(lib, deep) == [] and deep.action == "exists"


def test_a_chosen_alternative_replaces_the_place_but_keeps_the_learner_edits():
    d = place("umbrella", None, umbrella_child_ids=[1, 2], scaffold=[], personal_context="ctx",
              alternatives=[Choice(action="attach", anchor_id=5, why_not="w"),
                            Choice(action="umbrella", anchor_id=None, why_not="w")])
    assert d.target() is d
    d.chosen = 0
    t = d.target()
    assert (t.action, t.anchor_id, t.umbrella_child_ids, t.personal_context) == ("attach", 5, [], "ctx")
    d.chosen = 1
    assert d.target().umbrella_child_ids == [1, 2]


# ---------------------------------------------------------------- the recorded Finance umbrella


def load_prototype_library(conn, path: Path) -> None:
    """A placement-track library file (ids n1..nN, parents first) as store rows with the same ids; each node's
    request becomes its placement's text."""
    lib = json.loads(path.read_text())
    placements: dict[str, int] = {}
    ords: dict[str | None, int] = {}
    with conn:
        for n in lib["nodes"]:
            if n["request"] not in placements:
                placements[n["request"]] = store.start_placement(conn, U, "topic", n["request"])
            ords[n["parent"]] = ords.get(n["parent"], -1) + 1
            conn.execute(
                "INSERT INTO nodes (id, user_id, parent_id, ord, title, summary, difficulty, learner_context,"
                " placement_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (int(n["id"][1:]), U, n["parent"] and int(n["parent"][1:]), ords[n["parent"]], n["title"],
                 n["summary"], n["difficulty"], n["context"], placements[n["request"]]),
            )
    for l in lib["links"]:
        store.add_link(conn, U, int(l["src"][1:]), int(l["dst"][1:]), l["kind"], l["why"])


def as_prototype(conn) -> dict:
    """The store's library in the prototype file's terms: nodes by n-id, links as a set (related unordered)."""
    nodes = {
        f"n{r['id']}": {"parent": r["parent_id"] and f"n{r['parent_id']}", "title": r["title"], "summary": r["summary"],
                        "difficulty": r["difficulty"], "context": r["learner_context"], "request": r["text"]}
        for r in conn.execute("SELECT n.*, p.text FROM nodes n JOIN placements p ON p.id = n.placement_id")
    }
    links = {(f"n{r['src_id']}", f"n{r['dst_id']}", r["kind"], r["why"]) for r in conn.execute("SELECT * FROM links")}
    return {"nodes": nodes, "links": links}


def prototype_file(path: Path) -> dict:
    lib = json.loads(path.read_text())

    def pair(l):  # the store keeps a related link once, lower id first
        ends = sorted((l["src"], l["dst"]), key=lambda i: int(i[1:])) if l["kind"] == "related" else (l["src"], l["dst"])
        return (*ends, l["kind"], l["why"])

    return {"nodes": {n["id"]: {k: n[k] for k in ("parent", "title", "summary", "difficulty", "context", "request")}
                      for n in lib["nodes"]},
            "links": {pair(l) for l in lib["links"]}}


def test_replaying_the_recorded_finance_umbrella_reproduces_lib_6_and_undo_restores_lib_5(conn):
    load_prototype_library(conn, RUNS / "eval" / "lib_5.json")
    assert as_prototype(conn) == prototype_file(RUNS / "eval" / "lib_5.json")
    rows_before = [dict(r) for r in conn.execute("SELECT * FROM nodes ORDER BY id")]
    links_before = [dict(r) for r in conn.execute("SELECT * FROM links ORDER BY id")]
    lib = Library.load(conn, U)
    assert len(lib.nodes) == 281 and check_tree(lib) == []

    step = json.loads((RUNS / "eval" / "step05.json").read_text())
    summary = step["summary"]
    assert (summary["action"], summary["anchor"], summary["moves"]) == (
        "umbrella", "(top level)", ["Private Equity -> under Finance"])
    private_equity = next(i for i in lib.roots() if lib.nodes[i].title == "Private Equity")
    d = Decision(action="umbrella", anchor_id=None, topic_title=summary["topic"],
                 personal_context=summary["context"], umbrella_child_ids=[private_equity])
    ops, problems = build_ops(lib, d, Subtree.model_validate(step["info"]["generate"]["subtree"]))
    assert problems == []
    pid = store.start_placement(conn, U, "topic", step["request"])
    applied = store.apply_ops(conn, U, pid, ops, decision=d.model_dump())
    assert (len(applied["created"]), applied["moved"], len(applied["links"]), applied["rejected"]) == (
        38, [private_equity], 11, [])
    assert as_prototype(conn) == prototype_file(RUNS / "eval" / "lib_6.json")
    assert check_tree(Library.load(conn, U)) == []

    store.undo_placement(conn, U, pid)
    assert [dict(r) for r in conn.execute("SELECT * FROM nodes ORDER BY id")] == rows_before
    assert [dict(r) for r in conn.execute("SELECT * FROM links ORDER BY id")] == links_before
