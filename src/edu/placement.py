"""Topic placement: where a requested topic belongs in the learner's library, and the new branch that goes there.

A topic placement is one job in the structure slot:
  0. lexical hints (BM25, code)  1. the full library outline  2. LOCATE (Claude)  3. code checks + policies
  4. gate  5. GENERATE (Claude)  6. validate into store ops (one fix-up call, then a logged repair)
  7. store.apply_ops  8. cross-link pass (Claude, its own job) under the same placement id, so Undo removes its
  links too (and cancels the pass while it runs).
An expand is a placement of kind "expand": steps 5-8 as a deepen under the clicked node; an empty deepen marks the
node not expandable.

Contracts other modules rely on:

- Every Claude call goes through edu.llm.structured with web=False, interactive=True. Prompts name nodes n<id>.
- placements.decision holds a Decision (store ids): the Locate output after the policies, the learner's pick
  (`chosen`: an index into `alternatives`, None for the proposal) and their umbrella/context edits.
- Gate: an umbrella always waits for the learner (awaiting_choice); so does a proposal with confidence below
  CONFIDENT. Everything else commits at once and the card keeps offering the alternatives and Undo. A placement
  that waits holds no job; choose() starts one.
- Policies: `exists` becomes `deepen` when the node has fewer than MIN_DEPTH_BELOW levels beneath it; a personal
  context already stored on the anchor or an ancestor is dropped.
- The personal context is stored on each new node that hangs from an existing node (the branch root, or each
  chain root of a deepen); the stored decision keeps it for the card.
- Placement events {"type":"placement","placement_id","kind","status","message","card"?,"node_ids"?} with status
  locating, located, awaiting_choice, generating, applied, linked, failed, cancelled or undone. located and linked
  are events only: the stored status stays generating/applied. Whoever cancels a job (cancel, choose, undo)
  writes the status; the job itself only writes failed.
- A placement that creates nodes runs two jobs: the branch in the structure slot (ending at `applied`, so the
  clients' graph refetch spawns it) and then the cross-link pass in the links slot (ending after `linked`). Both
  results are {placement_id, action, focus_id, created, moved, links, rejected}; the link pass's adds its links and
  rejections.
"""

import asyncio
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable
from contextlib import closing
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from edu import db, llm, store
from edu.jobs import LIVE, JobManager
from edu.library import (
    BM25,
    MAX_DEPTH,
    NODE_REF,
    Library,
    NodeId,
    check_tree,
    ref,
    title_key,
)

log = logging.getLogger(__name__)

_PROMPTS = Path(__file__).parent / "prompts"
LOCATE_SYSTEM = (_PROMPTS / "locate.md").read_text()
GENERATE_SYSTEM = (_PROMPTS / "generate.md").read_text()
LINKS_SYSTEM = (_PROMPTS / "links.md").read_text()

Action = Literal["new_subject", "attach", "deepen", "exists", "umbrella"]
CONFIDENT = 0.7  # a proposal below this waits for the learner's choice
MIN_DEPTH_BELOW = 2  # an explicitly requested topic ends with at least 2 levels beneath its node
SIZE = {"new_subject": (20, 45), "umbrella": (12, 45), "attach": (8, 40), "deepen": (3, 30)}  # logged when outside
HINTS = 8


class PlacementError(RuntimeError):
    """Claude's output stayed invalid after its fix-up, or the chosen place no longer exists."""


class ChoiceError(ValueError):
    """The learner's pick cannot be generated (an unknown alternative, umbrella children that do not fit)."""


# ---------------------------------------------------------------- what Claude returns (node refs are "n<id>")


class Alternative(BaseModel):
    action: Action
    anchor_id: str | None
    why_not: str


class Locate(BaseModel):
    rationale: str
    topic_title: str
    personal_context: str
    action: Action
    anchor_id: str | None
    umbrella_child_ids: list[str]
    scaffold: list[str]
    related_ids: list[str]
    alternatives: list[Alternative]
    confidence: float


class GenNode(BaseModel):
    key: str
    parent: str | None
    title: str
    summary: str
    difficulty: Literal[1, 2, 3, 4]


class GenLink(BaseModel):
    src: str
    dst: str
    kind: Literal["builds_on", "related"]
    why: str


class Subtree(BaseModel):
    nodes: list[GenNode]
    links: list[GenLink]


class Links(BaseModel):
    links: list[GenLink]


# ---------------------------------------------------------------- the decision, with store ids


class Choice(BaseModel):
    action: Action
    anchor_id: int | None
    why_not: str


class Decision(BaseModel):
    action: Action
    anchor_id: int | None
    topic_title: str
    personal_context: str = ""
    umbrella_child_ids: list[int] = []
    scaffold: list[str] = []
    related_ids: list[int] = []
    alternatives: list[Choice] = []
    confidence: float = 1.0
    rationale: str = ""
    raw_action: Action | None = None  # the model's action before the policies; None for an expand
    policy: list[str] = []  # what the policies changed
    chosen: int | None = None  # the alternative the learner picked; None = the proposal

    def target(self) -> "Decision":
        """The place to generate: the proposal, or the chosen alternative (which has no scaffold)."""
        if self.chosen is None:
            return self
        alt = self.alternatives[self.chosen]
        return self.model_copy(update={
            "action": alt.action, "anchor_id": alt.anchor_id, "scaffold": [],
            "umbrella_child_ids": self.umbrella_child_ids if alt.action == "umbrella" else [],
        })


def parse_locate(lib: Library, loc: Locate) -> tuple[Decision, list[str]]:
    """Resolve n<id> refs against the library and check the result; returns (decision, problems)."""
    problems: list[str] = []

    def node(r: str | None, what: str) -> int | None:
        if r is None:
            return None
        m = NODE_REF.fullmatch(r.strip())
        if m and int(m[1]) in lib.nodes:
            return int(m[1])
        problems.append(f"{what} {r!r} is not a node id in the outline")
        return None

    def nodes(refs: list[str], what: str) -> list[int]:
        return [i for i in (node(r, what) for r in refs) if i is not None]

    d = Decision(
        action=loc.action, anchor_id=node(loc.anchor_id, "anchor_id"), topic_title=loc.topic_title.strip(),
        personal_context=loc.personal_context.strip(),
        umbrella_child_ids=nodes(loc.umbrella_child_ids, "umbrella child"),
        scaffold=[s.strip() for s in loc.scaffold], related_ids=nodes(loc.related_ids, "related id"),
        alternatives=[Choice(action=a.action, anchor_id=node(a.anchor_id, "alternative anchor_id"), why_not=a.why_not)
                      for a in loc.alternatives],
        confidence=loc.confidence, rationale=loc.rationale,
    )
    return d, problems + check_decision(lib, d)


def check_decision(lib: Library, d: Decision) -> list[str]:
    """Structural rules for a place (a proposal or the learner's pick) against the current library."""
    p: list[str] = []
    a = d.anchor_id
    if d.action == "new_subject":
        if a is not None:
            p.append("new_subject must have anchor_id null")
        if len(d.scaffold) > 2:
            p.append(f"scaffold has {len(d.scaffold)} entries; at most 2")
        existing = {title_key(n.title): i for i, n in lib.nodes.items()}
        for s in d.scaffold:
            if title_key(s) in existing:
                e = existing[title_key(s)]
                p.append(f"scaffold {s!r} already exists as {ref(e)} ({lib.path_str(e)}): attach under it instead")
    elif d.scaffold:
        p.append("scaffold is only for new_subject")
    if d.action in ("attach", "deepen", "exists"):
        if a not in lib.nodes:
            p.append(f"{d.action} needs anchor_id of an existing node")
        elif d.action == "attach" and lib.depth(a) + 3 >= MAX_DEPTH:  # its third level must be <= MAX_DEPTH - 1
            p.append(f"attaching a 3-level branch under {ref(a)} would exceed depth {MAX_DEPTH - 1}")
        elif d.action == "deepen" and lib.depth(a) + 1 >= MAX_DEPTH:
            p.append(f"{ref(a)} is at the deepest level ({MAX_DEPTH - 1}); nothing can go beneath it")
    if d.action == "umbrella":
        if not d.umbrella_child_ids:
            p.append("umbrella needs umbrella_child_ids")
        if a is not None and a not in lib.nodes:
            p.append(f"umbrella anchor {ref(a)} is not an existing node")
        base = 0 if a is None or a not in lib.nodes else lib.depth(a) + 1  # the umbrella node's level
        for c in d.umbrella_child_ids:
            if c not in lib.nodes:
                p.append(f"umbrella child {ref(c)} is not an existing node")
            elif lib.nodes[c].parent != a:
                parent = lib.nodes[c].parent
                p.append(f"umbrella child {ref(c)} has parent {ref(parent) if parent is not None else 'null'}, "
                         f"not the anchor {ref(a) if a is not None else 'null'}")
            elif base + 1 + lib.height(c) >= MAX_DEPTH:
                p.append(f"moving {ref(c)} under a new umbrella would push its subtree past depth {MAX_DEPTH - 1}")
    if len(d.related_ids) > 8:
        p.append(f"{len(d.related_ids)} related_ids; at most 8")
    if len(d.alternatives) > 3:
        p.append(f"{len(d.alternatives)} alternatives; at most 3")
    for k, alt in enumerate(d.alternatives):
        if alt.action in ("attach", "deepen", "exists") and alt.anchor_id not in lib.nodes:
            p.append(f"alternative {k} ({alt.action}) needs anchor_id of an existing node")
        if alt.action == "new_subject" and alt.anchor_id is not None:
            p.append(f"alternative {k} (new_subject) must have anchor_id null")
    return p


def apply_policies(lib: Library, d: Decision) -> list[str]:
    """Deterministic rules on top of the model's decision (changes d); returns what was changed."""
    notes = []
    if d.action == "exists" and d.anchor_id in lib.nodes and lib.height(d.anchor_id) < MIN_DEPTH_BELOW:
        d.action = "deepen"
        notes.append(f"exists -> deepen: {lib.path_str(d.anchor_id)} has only {lib.height(d.anchor_id)} level(s) "
                     f"beneath it; a requested topic gets at least {MIN_DEPTH_BELOW}")
    inherited = title_key(" ".join(lib.contexts_on_path(d.anchor_id if d.anchor_id in lib.nodes else None)))
    ctx = title_key(d.personal_context) if d.personal_context else frozenset()
    if ctx and len(ctx & inherited) / len(ctx) >= 0.8:
        notes.append(f"dropped personal_context {d.personal_context!r}: already stored on an ancestor")
        d.personal_context = ""
    return notes


# ---------------------------------------------------------------- prompts


def lexical_hints(lib: Library, text: str) -> tuple[str, list[NodeId]]:
    """The hint block for LOCATE and the ids it names (top BM25 matches plus exact normalized-title matches)."""
    scores = BM25(lib).scores(text)
    top = sorted(scores, key=scores.get, reverse=True)[:HINTS]
    key = title_key(text)
    same = [i for i, n in lib.nodes.items() if title_key(n.title) == key]
    lines = []
    if same:
        lines.append("Nodes whose normalized title equals the request: "
                     + "; ".join(f"{ref(i)} ({lib.path_str(i)})" for i in same))
    if top:
        lines.append("Lexical matches (computed by code from shared words; may be noise, and they miss synonyms):")
        lines += [f"- {ref(i)}: {lib.path_str(i)}" for i in top]
    return "\n".join(lines), [*same, *(i for i in top if i not in same)]


def locate_prompt(lib: Library, text: str) -> str:
    hints, _ = lexical_hints(lib, text)
    return (f"Library outline:\n{lib.outline()}\n\n" + (f"{hints}\n\n" if hints else "")
            + f"The learner's request:\n<request>{text}</request>")


def placement_brief(lib: Library, t: Decision, text: str, kind: str) -> str:
    a = t.anchor_id
    ctx = lib.contexts_on_path(a) + ([t.personal_context] if t.personal_context else [])
    if kind == "expand":
        lines = ["The learner clicked Expand on the node below to go one level deeper."
                 + (f" They added: <request>{text}</request>" if text else "")]
    else:
        lines = [f"The learner's request: <request>{text}</request>"]
    lines += [f"Topic: {t.topic_title}", f"Learner context: {'; '.join(ctx) if ctx else '(none)'}",
              f"Action: {t.action}"]
    if t.action == "new_subject" and t.scaffold:
        lines.append(f"The topic becomes a new subject under broader ancestors that the app creates: "
                     f"{' > '.join(t.scaffold)}. Give the topic's root node parent null; the app puts it under "
                     f"{t.scaffold[-1]}. Do not create nodes for those ancestors.")
    elif t.action == "new_subject":
        lines.append("The topic becomes a new top-level subject: the root node's parent is null.")
    elif t.action == "attach":
        siblings = ", ".join(f"{ref(c)} {lib.nodes[c].title}" for c in lib.children(a)) or "none"
        lines.append(f"The topic's root node goes under {ref(a)} ({lib.path_str(a)}): its parent is {ref(a)}. "
                     f"Its future siblings: {siblings}.")
    elif t.action == "deepen":
        lines.append(f"Deepen the existing node {ref(a)} ({lib.path_str(a)}). Its current subtree:")
        base = lib.depth(a)
        lines += ["  " * (lib.depth(i) - base) + f"{ref(i)} {lib.nodes[i].title}"
                  for i in [a, *sorted(lib.descendants(a), key=lambda i: lib.path(i))]]
    elif t.action == "umbrella":
        where = f"under {ref(a)} ({lib.path_str(a)})" if a is not None else "at the top level (parent null)"
        lines.append(f"Create the umbrella topic {where}. These existing nodes will move under it (the app moves "
                     "them; do not recreate their content): "
                     + "; ".join(f"{ref(c)} {lib.nodes[c].title} ({len(lib.descendants(c))} nodes below)"
                                 for c in t.umbrella_child_ids))
    if t.related_ids:
        lines.append("Related nodes elsewhere suggested by the placement step: "
                     + "; ".join(f"{ref(r)} ({lib.path_str(r)})" for r in t.related_ids if r in lib.nodes))
    return "\n".join(lines)


# ---------------------------------------------------------------- validating a subtree into store ops


def build_ops(lib: Library, t: Decision, st: Subtree) -> tuple[list[dict], list[str]]:
    """Turn a place + Claude's subtree into edu.store ops (new nodes by key); returns (ops, problems). Problems go
    back to Claude for one fix-up. Creates are ordered by level (parents first), then umbrella moves, then links."""
    problems: list[str] = []
    a = t.anchor_id
    scaffold_keys = [f"scaffold:{k}" for k in range(1, len(t.scaffold) + 1)] if t.action == "new_subject" else []
    keys = [n.key for n in st.nodes]
    for k in sorted({k for k in [*keys, *scaffold_keys] if [*keys, *scaffold_keys].count(k) > 1}):
        problems.append(f"duplicate key {k!r}")
    for k in keys:
        if NODE_REF.fullmatch(k):
            problems.append(f"key {k!r} uses the n<digits> form reserved for existing nodes")
    kset = set(keys)

    def resolve(r: str) -> NodeId | None:
        if r in kset:
            return r
        m = NODE_REF.fullmatch(r)
        return int(m[1]) if m and int(m[1]) in lib.nodes else None

    parent: dict[str, NodeId | None] = {}
    for n in st.nodes:
        parent[n.key] = None if n.parent is None else resolve(n.parent)
        if n.parent is not None and parent[n.key] is None:
            problems.append(f"{n.key}: parent {n.parent!r} is neither a new key nor a node id in the outline")
    roots = [n for n in st.nodes if parent[n.key] not in kset]
    top_parent = a if t.action in ("attach", "umbrella") else None
    if t.action in ("new_subject", "attach", "umbrella"):
        want = ref(top_parent) if top_parent is not None else "null"
        if len(roots) != 1:
            problems.append(f"expected exactly one branch root (a node whose parent is {want}); found {len(roots)}: "
                            f"{[(n.key, n.parent) for n in roots]}")
        for n in roots:
            if parent[n.key] != top_parent:
                problems.append(f"{n.key}: parent must be {want} (or a new key), got {n.parent!r}")
    elif t.action == "deepen":
        allowed = {a, *lib.descendants(a)}
        for n in roots:
            if parent[n.key] not in allowed:
                problems.append(f"{n.key}: parent {n.parent!r} must be {ref(a)} or one of its existing descendants")

    depths: dict[str, int] = {}

    def level(k: str, seen: tuple = ()) -> int:  # 0 for a chain root
        if k in seen:
            raise ValueError("cycle")
        p = parent[k]
        return 1 + level(p, (*seen, k)) if p in kset else 0

    try:
        depths = {k: level(k) for k in kset}
    except ValueError:
        problems.append("the new nodes' parent links contain a cycle")
    for k, dd in depths.items():
        base = k
        while parent[base] in kset:
            base = parent[base]
        base = parent[base]  # the existing node (or None) this chain hangs from
        if base is not None and base not in lib.nodes:
            continue  # an unknown parent, reported above
        if t.action == "deepen":
            below = (lib.depth(base) - lib.depth(a) if base is not None else 0) + dd + 1
            if below > 2:
                problems.append(f"{k}: {below} levels below {ref(a)}; a deepen adds at most 2 levels")
            absolute = (lib.depth(base) + 1 if base is not None else 0) + dd
        else:
            if dd + 1 > 3:
                problems.append(f"{k}: level {dd + 1} of the branch; the branch has at most 3 levels")
            absolute = len(scaffold_keys) + (lib.depth(base) + 1 if base is not None else 0) + dd
        if absolute >= MAX_DEPTH:
            problems.append(f"{k}: absolute depth {absolute} exceeds {MAX_DEPTH - 1}")

    existing = {}
    for i, n in lib.nodes.items():
        existing.setdefault(title_key(n.title), i)
    seen: dict[frozenset, str] = {}
    for title, key in [*zip(t.scaffold, scaffold_keys), *((n.title, n.key) for n in st.nodes)]:
        tk = title_key(title)
        if tk in existing:
            e = existing[tk]
            problems.append(f"{key} '{title}' duplicates existing {ref(e)} '{lib.nodes[e].title}' ({lib.path_str(e)}): "
                            "link to it, drop it, or qualify the title")
        if tk in seen:
            problems.append(f"{key} '{title}' duplicates new node {seen[tk]}")
        seen.setdefault(tk, key)
    if problems:
        return [], problems

    ops: list[dict] = [
        {"op": "create", "key": key, "parent": scaffold_keys[k - 1] if k else None, "title": title, "summary": "",
         "difficulty": 1}
        for k, (title, key) in enumerate(zip(t.scaffold, scaffold_keys))
    ]
    for n in sorted(st.nodes, key=lambda n: depths[n.key]):
        chain_root = parent[n.key] not in kset
        p = scaffold_keys[-1] if chain_root and scaffold_keys else parent[n.key]
        ops.append({"op": "create", "key": n.key, "parent": p, "title": n.title.strip(), "summary": n.summary.strip(),
                    "difficulty": n.difficulty, "learner_context": t.personal_context if chain_root else ""})
    moved = t.umbrella_child_ids if t.action == "umbrella" else []
    ops += [{"op": "move", "id": c, "to": roots[0].key} for c in moved]
    placed = lib.simulate(ops)
    new = kset | set(moved)
    pairs = {frozenset((l.src, l.dst)) for l in lib.links}
    for l in st.links:
        s, d = resolve(l.src), resolve(l.dst)
        if s is None or d is None:
            problems.append(f"link {l.src}->{l.dst}: unknown endpoint")
        elif s == d:
            problems.append(f"link {l.src}->{l.dst}: self link")
        elif s not in new and d not in new:
            problems.append(f"link {l.src}->{l.dst}: neither end is a new node")
        elif d in placed.ancestors(s) or s in placed.ancestors(d):
            problems.append(f"link {l.src}->{l.dst}: one end is an ancestor of the other (the tree already says so)")
        elif frozenset((s, d)) not in pairs:  # a pair already linked needs no second link
            pairs.add(frozenset((s, d)))
            ops.append({"op": "link", "src": s, "dst": d, "kind": l.kind, "why": l.why.strip()})
    problems += check_tree(lib.simulate(ops))
    return ops, problems


def repair(lib: Library, t: Decision, st: Subtree) -> tuple[list[dict], list[str]]:
    """After a failed fix-up: qualify titles that duplicate existing nodes and drop links that break a rule.
    Returns (ops, what was changed); PlacementError when the nodes themselves stay invalid."""
    notes = []
    st = st.model_copy(deep=True)
    existing = {title_key(n.title) for n in lib.nodes.values()}
    for n in st.nodes:
        if title_key(n.title) in existing:
            old, n.title = n.title, f"{n.title} ({t.topic_title})"
            notes.append(f"renamed duplicate {old!r} -> {n.title!r}")
    ops, problems = build_ops(lib, t, Subtree(nodes=st.nodes, links=[]))
    if problems:
        raise PlacementError("the new branch stayed invalid after a fix-up and a repair: " + "; ".join(problems))
    kept: list[GenLink] = []
    for l in st.links:
        _, problems = build_ops(lib, t, Subtree(nodes=st.nodes, links=[*kept, l]))
        if problems:
            notes.append(f"dropped link {l.src}->{l.dst}: {problems[0]}")
        else:
            kept.append(l)
    ops, _ = build_ops(lib, t, Subtree(nodes=st.nodes, links=kept))
    return ops, notes


# ---------------------------------------------------------------- the Claude steps


async def locate(lib: Library, text: str) -> Decision:
    """LOCATE, checked, with one fix-up call; then the policies. PlacementError if still invalid."""
    prompt = locate_prompt(lib, text)
    loc = await llm.structured(label="locate", system=LOCATE_SYSTEM, prompt=prompt, schema=Locate, effort="medium",
                               interactive=True, timeout_s=600)
    d, problems = parse_locate(lib, loc)
    if problems:
        log.warning("locate for %r has problems; asking for one fix-up: %s", text, problems)
        fix = (f"{prompt}\n\nYour previous answer:\n{loc.model_dump_json(indent=1)}\n\nIt has these problems; return "
               "the corrected answer:\n- " + "\n- ".join(problems))
        loc = await llm.structured(label="locate_fix", system=LOCATE_SYSTEM, prompt=fix, schema=Locate,
                                   effort="medium", interactive=True, timeout_s=600)
        d, problems = parse_locate(lib, loc)
        if problems:
            raise PlacementError("the placement stayed invalid after one fix-up: " + "; ".join(problems))
    d.raw_action = d.action
    d.policy = apply_policies(lib, d)
    return d


async def generate(lib: Library, t: Decision, text: str, kind: str) -> list[dict]:
    """GENERATE the subtree for place t and validate it into ops (fix-up call, then a repair logged at ERROR)."""
    prompt = (f"Library outline:\n{lib.outline()}\n\nExisting cross-links:\n{lib.link_lines()}\n\n"
              f"Placement:\n{placement_brief(lib, t, text, kind)}")
    st = await llm.structured(label="generate", system=GENERATE_SYSTEM, prompt=prompt, schema=Subtree,
                              effort="medium", interactive=True, timeout_s=900)
    ops, problems = build_ops(lib, t, st)
    if problems:
        log.warning("generated subtree for %r has problems; asking for one fix-up: %s", t.topic_title, problems)
        fix = (f"{prompt}\n\nYour previous subtree:\n{st.model_dump_json(indent=1)}\n\nIt has these problems. "
               "Return the corrected full subtree:\n- " + "\n- ".join(problems))
        st = await llm.structured(label="generate_fix", system=GENERATE_SYSTEM, prompt=fix, schema=Subtree,
                                  effort="low", interactive=True, timeout_s=900)
        ops, problems = build_ops(lib, t, st)
        if problems:
            log.error("the fixed subtree for %r is still invalid (%s); repairing it", t.topic_title, problems)
            ops, notes = repair(lib, t, st)
            for note in notes:
                log.error("placement repair for %r: %s", t.topic_title, note)
    lo, hi = SIZE[t.action]
    if st.nodes and not lo <= len(st.nodes) <= hi:
        log.warning("%d new nodes for %s %r, outside the expected %d-%d", len(st.nodes), t.action, t.topic_title, lo, hi)
    return ops


def candidates(lib: Library, new: set[int], per_node: int = 4, limit: int = 40) -> list[int]:
    """Nodes in OTHER subjects that share words with the new nodes: BM25 top `per_node` each, `limit` in all."""
    subjects = {lib.root_of(n) for n in new}
    others = {i for i in lib.nodes if lib.root_of(i) not in subjects}
    bm = BM25(lib)
    score: dict[int, float] = {}
    for n in sorted(new):
        s = {k: v for k, v in bm.scores(f"{lib.nodes[n].title} {lib.nodes[n].summary}").items() if k in others}
        top = max(s.values(), default=1)
        for k in sorted(s, key=s.get, reverse=True)[:per_node]:
            score[k] = max(score.get(k, 0), s[k] / top)
    return sorted(score, key=score.get, reverse=True)[:limit]


async def link_pass(conn: sqlite3.Connection, user_id: int, placement_id: int,
                    created: list[int]) -> tuple[list[dict], list[dict]]:
    """Cross-subject links for a placement's new nodes, stored under its id. Returns (links added, rejected)."""
    lib = Library.load(conn, user_id)
    new = {i for i in created if i in lib.nodes}
    cands = candidates(lib, new)
    if not cands:
        return [], []
    new_lines = "\n".join(f"{ref(n)} {lib.path_str(n)} -- {lib.nodes[n].summary}" for n in sorted(new))
    cand_lines = "\n".join(f"{ref(c)} {lib.path_str(c)} -- {lib.nodes[c].summary}" for c in cands)
    out = await llm.structured(label="links", system=LINKS_SYSTEM, schema=Links, effort="low", interactive=True,
                               prompt=f"New branch:\n{new_lines}\n\nCandidates from other subjects:\n{cand_lines}",
                               timeout_s=600)
    added, rejected = [], []
    for l in out.links:
        ends = [NODE_REF.fullmatch(r.strip()) for r in (l.src, l.dst)]
        src, dst = (int(m[1]) if m else None for m in ends)
        if src not in lib.nodes or dst not in lib.nodes or (src in new) == (dst in new):
            rejected.append({**l.model_dump(), "reason": "needs one new node and one existing node"})
            continue
        try:
            added.append(store.add_link(conn, user_id, src, dst, l.kind, l.why, placement_id=placement_id))
        except (store.Conflict, store.NotFound) as e:
            rejected.append({**l.model_dump(), "reason": str(e)})
    return added, rejected


# ---------------------------------------------------------------- the card (what the learner sees)


def card(lib: Library, d: Decision) -> dict:
    """Preview data for a decision against the current library: where, why, the stored context, alternatives
    and, for an umbrella, the subjects that move and related siblings that do not."""
    t = d.target()

    def path(i: int | None) -> list[dict] | None:
        if i is None or i not in lib.nodes:
            return None
        return [{"id": a, "title": lib.nodes[a].title} for a in [*reversed(lib.ancestors(i)), i]]

    def brief(i: int) -> dict:
        return {"id": i, "title": lib.nodes[i].title, "total": 1 + len(lib.descendants(i))}

    umbrella = None
    if t.action == "umbrella":
        moving = [c for c in t.umbrella_child_ids if c in lib.nodes]
        near = {a for r in d.related_ids if r in lib.nodes for a in [r, *lib.ancestors(r)]}
        umbrella = {"moves": [brief(c) for c in moving],
                    "others": [brief(c) for c in lib.children(t.anchor_id) if c not in moving and c in near]}
    return {
        "action": t.action,
        "topic_title": d.topic_title,
        "rationale": d.rationale,
        "confidence": d.confidence,
        "raw_action": d.raw_action,
        "policy": d.policy,
        "chosen": d.chosen,
        "anchor": path(t.anchor_id),
        "scaffold": t.scaffold,
        "personal_context": d.personal_context,
        "inherited_context": lib.contexts_on_path(t.anchor_id if t.anchor_id in lib.nodes else None),
        "proposal": {"action": d.action, "anchor": path(d.anchor_id)},
        "alternatives": [{"action": a.action, "anchor": path(a.anchor_id), "why_not": a.why_not} for a in d.alternatives],
        "umbrella": umbrella,
    }


def _where(lib: Library, t: Decision) -> str:
    if t.action == "new_subject":
        return "New subject" + (f" under {' > '.join(t.scaffold)}" if t.scaffold else "")
    if t.action == "umbrella":
        return f"Umbrella over {', '.join(lib.nodes[c].title for c in t.umbrella_child_ids if c in lib.nodes)}"
    return {"attach": "Under", "deepen": "Deeper into", "exists": "Already in your library:"}[t.action] + (
        f" {lib.path_str(t.anchor_id)}" if t.anchor_id in lib.nodes else "")


def _focus_ids(t: Decision) -> list[int]:
    return t.umbrella_child_ids if t.action == "umbrella" else [t.anchor_id] if t.anchor_id is not None else []


# ---------------------------------------------------------------- the state machine (routes call these)


def _row(conn: sqlite3.Connection, user_id: int, placement_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM placements WHERE id = ? AND user_id = ?", (placement_id, user_id)).fetchone()
    if row is None:
        raise store.NotFound(f"placement {placement_id} not found")
    return row


def detail(conn: sqlite3.Connection, user_id: int, placement_id: int) -> dict:
    """GET /api/placements/{id}: the row with its decision and card (against the current library)."""
    row = dict(_row(conn, user_id, placement_id))
    decision = None if row["decision"] is None else Decision.model_validate_json(row["decision"])
    return {
        **{k: row[k] for k in ("id", "kind", "text", "anchor_id", "status", "focus_id", "error", "created_at",
                               "updated_at")},
        "decision": None if decision is None else decision.model_dump(),
        "card": None if decision is None else card(Library.load(conn, user_id), decision),
    }


def live_job(jobs: JobManager, placement_id: int) -> str | None:
    return next((j.id for j in jobs.jobs.values() if j.placement_id == placement_id and j.status in LIVE), None)


def _publish(jobs: JobManager, placement_id: int, kind: str, status: str, message: str, **extra) -> None:
    jobs.bus.publish({"type": "placement", "placement_id": placement_id, "kind": kind, "status": status,
                      "message": message, **extra})


def _job(jobs: JobManager, user_id: int, placement_id: int, kind: str, steps: Callable[[sqlite3.Connection],
         Awaitable[dict]], node_id: int | None = None) -> str:
    async def work() -> dict:
        with closing(db.connect()) as conn:
            try:
                return await steps(conn)
            except asyncio.CancelledError:
                raise  # the canceller (cancel, choose or undo) sets the status
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                store.set_placement_status(conn, user_id, placement_id, "failed", error=message)
                _publish(jobs, placement_id, kind, "failed", message)
                raise

    return jobs.start("placement", "structure", work, node_id=node_id, placement_id=placement_id)


def _result(placement_id: int, action: str, applied: dict | None = None) -> dict:
    applied = applied or {"focus_id": None, "created": [], "moved": [], "links": [], "rejected": []}
    return {"placement_id": placement_id, "action": action, "focus_id": applied["focus_id"],
            "created": applied["created"], "moved": applied["moved"], "links": applied["links"],
            "rejected": applied["rejected"]}


def _start_link_pass(jobs: JobManager, user_id: int, placement_id: int, kind: str, result: dict) -> None:
    """The cross-link pass as a job of its own after the branch job, so the branch job's end (on which clients
    refetch the graph) comes at `applied` and the links follow at `linked`. Its result is the branch job's plus the
    pass's links and rejections. A failed pass keeps the branch: ERROR log and a `linked` event saying so. So does a
    pass cancelled, queued or running, while the placement is still applied (a shutdown, or a CLI exiting before
    `linked`); Undo cancels it only after setting `undone`, which needs no log."""

    async def work() -> dict:
        with closing(db.connect()) as conn:
            try:
                links, rejected = await link_pass(conn, user_id, placement_id, result["created"])
            except Exception as exc:
                log.exception("placement %s: the cross-link pass failed", placement_id)
                _publish(jobs, placement_id, kind, "linked", f"No extra cross-links: the link pass failed ({exc})")
                return result
        _publish(jobs, placement_id, kind, "linked", f"{len(links)} cross-links to other subjects",
                 node_ids=sorted({i for l in links for i in (l["src_id"], l["dst_id"])}))
        return {**result, "links": [*result["links"], *(l["id"] for l in links)],
                "rejected": [*result["rejected"], *rejected]}

    def interrupted(task: asyncio.Task) -> None:
        if not task.cancelled():
            return
        with closing(db.connect()) as conn:
            if _row(conn, user_id, placement_id)["status"] == "applied":
                log.error("placement %s: the cross-link pass was cancelled before it finished; the branch stays "
                          "without cross-links to other subjects", placement_id)

    job_id = jobs.start("placement", "links", work, placement_id=placement_id)
    jobs.jobs[job_id].task.add_done_callback(interrupted)


async def _place(jobs: JobManager, conn: sqlite3.Connection, user_id: int, placement_id: int, kind: str,
                 d: Decision, text: str) -> dict:
    """Generate at d's target and apply it, then start the link-pass job. `exists` applies nothing and flies
    there."""
    t = d.target()
    lib = Library.load(conn, user_id)
    problems = check_decision(lib, t)
    if problems:
        raise PlacementError("the chosen place is not valid in the library now: " + "; ".join(problems))
    if t.action == "exists":
        applied = store.apply_ops(conn, user_id, placement_id, [], decision=d.model_dump(), focus=t.anchor_id)
        _publish(jobs, placement_id, kind, "applied", _where(lib, t), card=card(lib, d), node_ids=[t.anchor_id])
        return _result(placement_id, t.action, applied)
    store.set_placement_status(conn, user_id, placement_id, "generating", decision=d.model_dump())
    _publish(jobs, placement_id, kind, "generating",
             f"Going deeper into {lib.nodes[t.anchor_id].title}" if kind == "expand" else "Writing the new branch",
             card=card(lib, d), node_ids=_focus_ids(t))
    started = time.monotonic()
    ops = await generate(lib, t, text, kind)
    creates = [o for o in ops if o["op"] == "create"]
    branch = {o["key"] for o in creates if not o["key"].startswith("scaffold:")}
    # the galaxy flies to the new branch's root, or to the node a deepen went into
    focus = t.anchor_id if t.action == "deepen" else next(
        o["key"] for o in creates if o["key"] in branch and o["parent"] not in branch)
    applied = store.apply_ops(conn, user_id, placement_id, ops, decision=d.model_dump(), focus=focus)
    if applied["rejected"]:
        log.error("placement %s: the store rejected links that passed validation: %s", placement_id,
                  applied["rejected"])
    if not creates:
        store.patch_node(conn, user_id, t.anchor_id, {"expandable": False})
        message = f"Nothing deeper to add under {lib.nodes[t.anchor_id].title}"
    else:
        message = f"Added {len(creates)} topics" + (f" and moved {len(applied['moved'])}" if applied["moved"] else "")
    log.info("placement %s applied: %d created, %d moved, %d links in %.1f s", placement_id, len(applied["created"]),
             len(applied["moved"]), len(applied["links"]), time.monotonic() - started)
    _publish(jobs, placement_id, kind, "applied", message, node_ids=[*applied["created"], *applied["moved"]])
    result = _result(placement_id, t.action, applied)
    if applied["created"]:
        _start_link_pass(jobs, user_id, placement_id, kind, result)
    return result


def start_topic(jobs: JobManager, user_id: int, text: str) -> tuple[int, str]:
    """POST /api/topics: locate, then (unless the gate waits) generate and apply. Returns (placement_id, job_id)."""
    with closing(db.connect()) as conn:
        placement_id = store.start_placement(conn, user_id, "topic", text)
    _publish(jobs, placement_id, "topic", "locating", "Finding a place")

    async def steps(conn: sqlite3.Connection) -> dict:
        lib = Library.load(conn, user_id)
        d = await locate(lib, text)
        _publish(jobs, placement_id, "topic", "located", _where(lib, d), card=card(lib, d), node_ids=_focus_ids(d))
        if d.action == "umbrella" or d.confidence < CONFIDENT:
            store.set_placement_status(conn, user_id, placement_id, "awaiting_choice", decision=d.model_dump())
            why = ("Choose which subjects move under it" if d.action == "umbrella"
                   else f"Not sure where this goes (confidence {d.confidence:.2f}): choose a place")
            _publish(jobs, placement_id, "topic", "awaiting_choice", why, card=card(lib, d), node_ids=_focus_ids(d))
            return _result(placement_id, d.action)
        return await _place(jobs, conn, user_id, placement_id, "topic", d, text)

    return placement_id, _job(jobs, user_id, placement_id, "topic", steps)


def start_expand(jobs: JobManager, user_id: int, node_id: int, text: str) -> tuple[int, str]:
    """POST /api/nodes/{id}/expand: a deepen under the node (text is the angle); joins a running expand of it."""
    running = next((j for j in jobs.jobs.values()
                    if j.kind == "placement" and j.node_id == node_id and j.status in LIVE), None)
    if running is not None:
        return running.placement_id, running.id
    with closing(db.connect()) as conn:
        node = store.node_view(conn, user_id, node_id)
        if node["depth"] + 1 >= MAX_DEPTH:
            raise store.Conflict(f"node {node_id} is at the deepest level ({MAX_DEPTH - 1})")
        placement_id = store.start_placement(conn, user_id, "expand", text, anchor_id=node_id)
    d = Decision(action="deepen", anchor_id=node_id, topic_title=node["title"])

    async def steps(conn: sqlite3.Connection) -> dict:
        return await _place(jobs, conn, user_id, placement_id, "expand", d, text)

    return placement_id, _job(jobs, user_id, placement_id, "expand", steps, node_id=node_id)


def choose(jobs: JobManager, user_id: int, placement_id: int, pick: Literal["proposed"] | int,
           umbrella_child_ids: list[int] | None = None, learner_context: str | None = None) -> str:
    """Generate at the proposal or an alternative (cancelling a generation in progress). Conflict unless the
    placement is awaiting_choice, generating or undone; ChoiceError when the pick does not fit the library."""
    with closing(db.connect()) as conn:
        row = _row(conn, user_id, placement_id)
        if row["status"] not in ("awaiting_choice", "generating", "undone") or row["decision"] is None:
            raise store.Conflict(f"placement {placement_id} is {row['status']}")
        d = Decision.model_validate_json(row["decision"])
        if pick != "proposed" and not 0 <= pick < len(d.alternatives):
            raise ChoiceError(f"placement {placement_id} has {len(d.alternatives)} alternatives; no alternative {pick}")
        d.chosen = None if pick == "proposed" else pick
        if umbrella_child_ids is not None:
            d.umbrella_child_ids = umbrella_child_ids
        if learner_context is not None:
            d.personal_context = learner_context.strip()
        problems = check_decision(Library.load(conn, user_id), d.target())
        if problems:
            raise ChoiceError("; ".join(problems))
        running = live_job(jobs, placement_id)
        if running is not None:
            jobs.cancel(running)
        store.set_placement_status(conn, user_id, placement_id, "generating", decision=d.model_dump())
    kind, text = row["kind"], row["text"]

    async def steps(conn: sqlite3.Connection) -> dict:
        return await _place(jobs, conn, user_id, placement_id, kind, d, text)

    return _job(jobs, user_id, placement_id, kind, steps, node_id=row["anchor_id"] if kind == "expand" else None)


def cancel(jobs: JobManager, user_id: int, placement_id: int) -> None:
    """Stop a placement that is locating, awaiting_choice or generating (its claude process is killed)."""
    with closing(db.connect()) as conn:
        row = _row(conn, user_id, placement_id)
        if row["status"] not in ("locating", "awaiting_choice", "generating"):
            raise store.Conflict(f"placement {placement_id} is {row['status']}")
        running = live_job(jobs, placement_id)
        if running is not None:
            jobs.cancel(running)
        store.set_placement_status(conn, user_id, placement_id, "cancelled")
    _publish(jobs, placement_id, row["kind"], "cancelled", "Cancelled")


def undo(jobs: JobManager, user_id: int, placement_id: int) -> None:
    """Reverse an applied placement (store.undo_placement; Conflict when later work depends on it) and stop its
    link pass if that is still running."""
    with closing(db.connect()) as conn:
        row = _row(conn, user_id, placement_id)
        store.undo_placement(conn, user_id, placement_id)
    running = live_job(jobs, placement_id)
    if running is not None:
        jobs.cancel(running)
    _publish(jobs, placement_id, row["kind"], "undone", "Undone")
