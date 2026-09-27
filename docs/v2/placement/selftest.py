"""Offline checks of the validation and ops code (no LLM)."""
from lib import Library, Node, apply_ops, undo_ops, title_key, near_duplicate, BM25, subtree_relevance
from place import Locate, Subtree, GenNode, GenLink, build_ops, summarize

lib = Library()
def add(title, parent=None, ctx=""):
    i = lib.new_id(); lib.nodes[i] = Node(i, title, f"about {title}", parent, 1, ctx); return i
pe = add("Private equity"); lbo = add("Leveraged buyouts", pe); add("LBO model", lbo)
tax = add("US personal income taxes"); cg = add("Capital gains", tax)
cook = add("Cooking"); bake = add("Baking", cook)

assert title_key("Private equity basics") == title_key("Private Equity")
assert title_key("Capital gains taxes") == title_key("Taxes on capital gains")
assert near_duplicate("LBO model", "LBO modeling")
print("title_key ok", title_key("LBO modeling in depth"))

def loc(**kw):
    base = dict(rationale="", topic_title="t", personal_context="", action="attach", anchor_id=None,
                umbrella_child_ids=[], related_ids=[], alternatives=[], confidence=0.9, expand_ids=[])
    base.update(kw); return Locate(**base)

# umbrella: Finance over PE + taxes
d = loc(action="umbrella", anchor_id=None, umbrella_child_ids=[pe, tax], topic_title="Finance")
st = Subtree(nodes=[GenNode(key="finance", parent=None, title="Finance", summary="s", difficulty=1),
                    GenNode(key="corp", parent="finance", title="Corporate finance", summary="s", difficulty=2),
                    GenNode(key="npv", parent="corp", title="Net present value", summary="s", difficulty=2)],
            links=[GenLink(src="npv", dst=lbo, kind="related", why="x"),
                   GenLink(src="npv", dst="finance", kind="related", why="ancestor -> must be rejected")])
ops, problems, warnings = build_ops(lib, d, st, "Finance")
print("umbrella problems:", problems)
st.links.pop()
ops, problems, warnings = build_ops(lib, d, st, "Finance")
assert not problems, problems
before = lib.copy()
apply_ops(lib, ops)
assert lib.path_str(cg) == "Finance > US personal income taxes > Capital gains", lib.path_str(cg)
undo_ops(lib, ops)
assert lib.path_str(cg) == "US personal income taxes > Capital gains"
assert set(lib.nodes) == set(before.nodes) and lib.links == before.links
print("umbrella apply/undo ok; summary:", summarize(lib, d, ops)["moves"])

# duplicate detection + depth limits
d = loc(action="attach", anchor_id=cook, topic_title="Sourdough")
st = Subtree(nodes=[GenNode(key="sd", parent=cook, title="Sourdough bread", summary="s", difficulty=1),
                    GenNode(key="b", parent="sd", title="Baking", summary="dup", difficulty=1),
                    GenNode(key="c", parent="b", title="Starter", summary="s", difficulty=1),
                    GenNode(key="e", parent="c", title="Too deep", summary="s", difficulty=1)], links=[])
_, problems, _ = build_ops(lib, d, st, "Sourdough")
print("attach problems:", problems)
assert any("duplicates existing" in p for p in problems) and any("at most 3 levels" in p for p in problems)

# deepen
d = loc(action="deepen", anchor_id=lbo, topic_title="LBO modeling")
st = Subtree(nodes=[GenNode(key="ds", parent=lbo, title="Debt schedule", summary="s", difficulty=3),
                    GenNode(key="cs", parent="ds", title="Cash sweep", summary="s", difficulty=3),
                    GenNode(key="x", parent="cs", title="Too deep", summary="s", difficulty=3),
                    GenNode(key="bad", parent=cook, title="Elsewhere", summary="s", difficulty=3)], links=[])
_, problems, _ = build_ops(lib, d, st, "LBO")
print("deepen problems:", problems)

# retrieval
s = BM25(lib).scores("How capital gains are taxed")
print("bm25:", {lib.nodes[k].title: round(v, 2) for k, v in s.items()})
print("rel:", {lib.nodes[k].title: round(v, 2) for k, v in subtree_relevance(lib, s).items()})

# ids advance on apply and are never reused after undo
lib2 = Library()
d = loc(action="new_subject", topic_title="A")
st = Subtree(nodes=[GenNode(key="a", parent=None, title="Alpha", summary="s", difficulty=1)], links=[])
ops, pr, _ = build_ops(lib2, d, st, "A"); apply_ops(lib2, ops)
st2 = Subtree(nodes=[GenNode(key="b", parent=None, title="Beta", summary="s", difficulty=1)], links=[])
ops2, pr, _ = build_ops(lib2, d, st2, "B"); apply_ops(lib2, ops2)
assert sorted(lib2.nodes) == ["n1", "n2"], sorted(lib2.nodes)
undo_ops(lib2, ops2)
ops3, pr, _ = build_ops(lib2, d, st2, "B"); assert ops3[0]["id"] == "n3", ops3[0]["id"]
print("id allocation ok")

# context dedupe policy
from place import apply_policies
lib3 = Library()
r = lib3.new_id(); lib3.nodes[r] = Node(r, "Music Theory", "s", None, 1, "Wants to learn music theory as applied to the guitar")
d = loc(action="attach", anchor_id=r, personal_context="Learning music theory as applied to the guitar")
print(apply_policies(lib3, d)); assert d.personal_context == ""
d = loc(action="attach", anchor_id=r, personal_context="I play in a jazz trio")
apply_policies(lib3, d); assert d.personal_context == "I play in a jazz trio"
d = loc(action="exists", anchor_id=r)
print(apply_policies(lib3, d)); assert d.action == "deepen"
print("policies ok")
