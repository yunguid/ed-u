"""Topic placement prototype: locate -> generate -> validate (-> one fix-up) -> ops (preview / apply / undo).

Approaches compared:
  B "two-stage": locate (small output) then generate (the subtree), both over the library outline.
  A "single":    one call returns the placement and the subtree together.
  C "descent":   locate over a collapsed outline (roots + areas); the model asks to open branches
                 (expand_ids) level by level, optionally pre-opened by lexical retrieval ("fisheye").
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from edu import llm
from lib import (MAX_DEPTH, BM25, Library, Link, Node, apply_ops, check_tree, near_duplicate, subtree_relevance,
                 title_key, undo_ops)

HERE = Path(__file__).parent
LOCATE_SYS = (HERE / "prompts" / "locate.md").read_text()
GENERATE_SYS = (HERE / "prompts" / "generate.md").read_text()
SINGLE_SYS = (HERE / "prompts" / "single.md").read_text() if (HERE / "prompts" / "single.md").exists() else ""
Action = Literal["new_subject", "attach", "deepen", "exists", "umbrella"]
EXISTING = re.compile(r"n\d+")


# ------------------------------------------------------------------------------------------------ schemas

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
    related_ids: list[str]
    alternatives: list[Alternative]
    confidence: float
    expand_ids: list[str]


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


class Single(BaseModel):
    """Approach A: placement and subtree in one call."""
    rationale: str
    topic_title: str
    personal_context: str
    action: Action
    anchor_id: str | None
    umbrella_child_ids: list[str]
    related_ids: list[str]
    alternatives: list[Alternative]
    confidence: float
    nodes: list[GenNode]
    links: list[GenLink]


# ------------------------------------------------------------------------------------------------ prompts

def lexical_hints(lib: Library, text: str, k: int = 8) -> str:
    if not lib.nodes:
        return ""
    scores = BM25(lib).scores(text)
    top = sorted(scores, key=scores.get, reverse=True)[:k]
    same = [nid for nid, n in lib.nodes.items() if title_key(n.title) == title_key(text)]
    lines = []
    if same:
        lines.append("Nodes whose normalized title equals the request: " +
                     "; ".join(f"{i} ({lib.path_str(i)})" for i in same))
    if top:
        lines.append("Lexical matches (computed by code from shared words; may be noise, and they miss synonyms):")
        lines += [f"- {i}: {lib.path_str(i)}" for i in top]
    return "\n".join(lines)


def fisheye_expand(lib: Library, text: str, k: int = 3) -> set[str]:
    """Subjects to show fully: the k with the highest propagated lexical relevance."""
    rel = subtree_relevance(lib, BM25(lib).scores(text))
    roots = sorted((r for r in lib.roots() if rel.get(r, 0) > 0), key=lambda r: rel[r], reverse=True)
    return set(roots[:k])


def locate_prompt(lib: Library, text: str, outline: str) -> str:
    hints = "" if os.environ.get("PLACEMENT_NO_HINTS") else lexical_hints(lib, text)
    return (f"Library outline:\n{outline}\n\n" + (f"{hints}\n\n" if hints else "") +
            f"The learner's request:\n<request>{text}</request>")


def check_locate(lib: Library, d: Locate | Single) -> list[str]:
    p = []
    ids = set(lib.nodes)
    a = d.anchor_id
    if d.action == "new_subject" and a is not None:
        p.append("new_subject must have anchor_id null")
    if d.action in ("attach", "deepen", "exists"):
        if a not in ids:
            p.append(f"{d.action} needs anchor_id of an existing node, got {a!r}")
        elif d.action == "attach" and lib.depth(a) + 3 > MAX_DEPTH:
            p.append(f"attaching under {a} would exceed depth {MAX_DEPTH - 1}")
    if d.action == "umbrella":
        kids = d.umbrella_child_ids
        if not kids:
            p.append("umbrella needs umbrella_child_ids")
        for c in kids:
            if c not in ids:
                p.append(f"umbrella child {c!r} is not an existing node")
            elif lib.nodes[c].parent != a:
                p.append(f"umbrella child {c} has parent {lib.nodes[c].parent}, not the anchor {a}")
        if a is not None and a not in ids:
            p.append(f"umbrella anchor {a!r} is not an existing node")
    for r in d.related_ids:
        if r not in ids:
            p.append(f"related id {r!r} is not an existing node")
    return p


async def locate(lib: Library, text: str, *, mode: str = "full", effort: str = "medium",
                 label: str = "locate") -> tuple[Locate, dict]:
    """mode: full | fisheye (collapsed at depth 1, top-3 lexical subjects opened) | descent (collapsed, no
    retrieval). In fisheye/descent the model may ask to open up to 3 branches per round, up to 3 rounds."""
    info = {"rounds": 0, "prompt_chars": [], "latency_s": 0.0, "expanded": []}
    expand: set[str] = set()
    if mode == "fisheye":
        expand = fisheye_expand(lib, text)
    t0 = time.monotonic()
    for round_ in range(3):
        outline = lib.outline() if mode == "full" else lib.outline(expand=expand, collapse_depth=1)
        prompt = locate_prompt(lib, text, outline)
        if round_ == 2:
            prompt += "\n\nThis is the last round: decide now; leave expand_ids empty."
        info["prompt_chars"].append(len(prompt))
        info["rounds"] += 1
        d = await llm.structured(label=f"{label}_{mode}", system=LOCATE_SYS, prompt=prompt, schema=Locate,
                                 effort=effort, timeout_s=600)
        new = [e for e in d.expand_ids if e in lib.nodes and e not in expand]
        if mode == "full" or not new or round_ == 2:
            break
        expand |= set(new[:3])
        info["expanded"].append(new[:3])
    problems = check_locate(lib, d)
    if problems:
        info["locate_fix"] = problems
        prompt += (f"\n\nYour previous answer:\n{d.model_dump_json(indent=1)}\n\nIt has these problems; return "
                   "the corrected answer:\n- " + "\n- ".join(problems))
        d = await llm.structured(label=f"{label}_fix", system=LOCATE_SYS, prompt=prompt, schema=Locate,
                                 effort=effort, timeout_s=600)
        info["locate_fix_after"] = check_locate(lib, d)
    info["latency_s"] = round(time.monotonic() - t0, 1)
    return d, info


def placement_brief(lib: Library, d: Locate | Single, text: str) -> str:
    a = d.anchor_id
    ctx = [c for c in lib.contexts_on_path(a)] + ([d.personal_context] if d.personal_context else [])
    lines = [f"The learner's request: <request>{text}</request>",
             f"Topic: {d.topic_title}",
             f"Learner context: {'; '.join(ctx) if ctx else '(none)'}",
             f"Action: {d.action}"]
    if d.action == "new_subject":
        lines.append("The topic becomes a new top-level subject: the root node's parent is null.")
    elif d.action == "attach":
        lines.append(f"The topic's root node goes under {a} ({lib.path_str(a)}): its parent is {a}. "
                     f"Its future siblings: {', '.join(f'{c} {lib.nodes[c].title}' for c in lib.children(a)) or 'none'}.")
    elif d.action == "deepen":
        lines.append(f"Deepen the existing node {a} ({lib.path_str(a)}). Its current subtree:")
        sub = lib.copy()
        lines.append("\n".join(l for l in sub.outline().splitlines()
                               if l.strip().split(" ", 1)[0] in {a, *lib.descendants(a)}))
    elif d.action == "umbrella":
        where = f"under {a} ({lib.path_str(a)})" if a else "at the top level (parent null)"
        lines.append(f"Create the umbrella topic {where}. These existing nodes will move under it (the app moves "
                     f"them; do not recreate their content): " +
                     "; ".join(f"{c} {lib.nodes[c].title} ({len(lib.descendants(c))} nodes below)"
                               for c in d.umbrella_child_ids))
    if d.related_ids:
        lines.append("Related nodes elsewhere suggested by the placement step: " +
                     "; ".join(f"{r} ({lib.path_str(r)})" for r in d.related_ids if r in lib.nodes))
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ validation

SIZE = {"new_subject": (20, 45), "umbrella": (12, 45), "attach": (8, 40), "deepen": (3, 30)}


def build_ops(lib: Library, d: Locate | Single, st: Subtree | Single, request: str) -> tuple[list[dict], list[str], list[str]]:
    """Turn a decision + subtree into ops on `lib`; return (ops, problems, warnings). Problems go back to the
    model for one fix-up; warnings are shown in the preview."""
    problems: list[str] = []
    warnings: list[str] = []
    ids = set(lib.nodes)
    keys = [n.key for n in st.nodes]
    a = d.anchor_id
    moved = set(d.umbrella_child_ids) if d.action == "umbrella" else set()

    for k in {k for k in keys if keys.count(k) > 1}:
        problems.append(f"duplicate key {k!r}")
    for k in keys:
        if EXISTING.fullmatch(k):
            problems.append(f"key {k!r} uses the n<digits> form reserved for existing nodes")
    kset = set(keys)

    # parent rules per action
    top_parent = a if d.action in ("attach", "umbrella") else None
    roots = [n for n in st.nodes if n.parent not in kset]
    if d.action in ("new_subject", "attach", "umbrella"):
        if len(roots) != 1:
            problems.append(f"expected exactly one branch root (a node whose parent is {top_parent!r}); found "
                            f"{len(roots)}: {[(n.key, n.parent) for n in roots]}")
        for n in roots:
            if n.parent != top_parent:
                problems.append(f"{n.key}: parent must be {top_parent!r} (or a new key), got {n.parent!r}")
    elif d.action == "deepen":
        allowed = {a, *lib.descendants(a)} if a in ids else set()
        for n in roots:
            if n.parent not in allowed:
                problems.append(f"{n.key}: parent {n.parent!r} must be {a} or one of its existing descendants")

    # depth: relative levels and absolute limit
    by_key = {n.key: n for n in st.nodes}

    def rel_depth(k: str, seen=()) -> int:
        n = by_key[k]
        if k in seen:
            raise ValueError("cycle")
        return 0 if n.parent not in kset else 1 + rel_depth(n.parent, (*seen, k))

    try:
        depths = {k: rel_depth(k) for k in kset}
    except (ValueError, RecursionError):
        problems.append("the new nodes' parent links contain a cycle")
        depths = {}
    if depths:
        for k, dd in depths.items():
            base = base_of(by_key, k, kset)  # the existing node (or None) this new chain hangs from
            if d.action == "deepen":
                below = (lib.depth(base) - lib.depth(a) if base in ids and a in ids else 0) + dd + 1
                if below > 2:
                    problems.append(f"{k}: {below} levels below {a}; a deepen adds at most 2 levels")
                abs_depth = lib.depth(base) + 1 + dd if base in ids else None
            else:
                if dd + 1 > 3:
                    problems.append(f"{k}: level {dd + 1} of the branch; the branch has at most 3 levels")
                abs_depth = (-1 if base is None else lib.depth(base)) + 1 + dd if (base is None or base in ids) else None
            if abs_depth is not None and abs_depth >= MAX_DEPTH:
                problems.append(f"{k}: absolute depth {abs_depth} exceeds {MAX_DEPTH - 1}")

    lo, hi = SIZE.get(d.action, (0, 999))
    if not lo <= len(st.nodes) <= hi:
        warnings.append(f"{len(st.nodes)} nodes, outside the expected {lo}-{hi} for {d.action}")

    # duplicate titles: library-wide (normalized, order-insensitive) and inside the proposal
    lib_keys: dict[frozenset, str] = {}
    for nid, n in lib.nodes.items():
        lib_keys.setdefault(title_key(n.title), nid)
    seen_titles: dict[frozenset, str] = {}
    for n in st.nodes:
        tk = title_key(n.title)
        if tk in lib_keys:
            e = lib_keys[tk]
            problems.append(f"{n.key} '{n.title}' duplicates existing {e} '{lib.nodes[e].title}' "
                            f"({lib.path_str(e)}): link to it, drop it, or qualify the title")
        if tk in seen_titles:
            problems.append(f"{n.key} '{n.title}' duplicates new node {seen_titles[tk]}")
        seen_titles.setdefault(tk, n.key)
    for n in st.nodes:
        for nid, e in lib.nodes.items():
            if title_key(n.title) != title_key(e.title) and near_duplicate(n.title, e.title):
                warnings.append(f"near-duplicate: new '{n.title}' ~ existing {nid} '{e.title}' ({lib.path_str(nid)})")

    # tentative ops
    ops: list[dict] = []
    tmp = lib.copy()
    key_to_id: dict[str, str] = {}
    if not problems:
        ctx_root = d.personal_context
        for n in sorted(st.nodes, key=lambda n: depths.get(n.key, 0)):
            nid = tmp.new_id()
            key_to_id[n.key] = nid
        for n in sorted(st.nodes, key=lambda n: depths.get(n.key, 0)):
            parent = key_to_id.get(n.parent, n.parent)
            is_root = n.parent not in kset and d.action != "deepen"
            node = Node(id=key_to_id[n.key], title=n.title, summary=n.summary, parent=parent,
                        difficulty=n.difficulty, context=ctx_root if is_root else "", request=request)
            ops.append({"op": "create", "id": node.id, "node": node.__dict__.copy()})
        if d.action == "umbrella":
            root_id = key_to_id[roots[0].key]
            for c in d.umbrella_child_ids:
                ops.append({"op": "move", "id": c, "from": lib.nodes[c].parent, "to": root_id})
        apply_ops(tmp, ops)
        new_ids = set(key_to_id.values()) | moved
        seen_links = set()
        for l in st.links:
            s, t = key_to_id.get(l.src, l.src), key_to_id.get(l.dst, l.dst)
            if s not in tmp.nodes or t not in tmp.nodes:
                problems.append(f"link {l.src}->{l.dst}: unknown endpoint")
                continue
            if s == t:
                problems.append(f"link {l.src}->{l.dst}: self link")
                continue
            if s not in new_ids and t not in new_ids:
                problems.append(f"link {l.src}->{l.dst}: neither end is a new node")
                continue
            if t in tmp.ancestors(s) or s in tmp.ancestors(t):
                problems.append(f"link {l.src}->{l.dst}: one end is an ancestor of the other (the tree already says so)")
                continue
            if (s, t) in seen_links:
                continue
            seen_links.add((s, t))
            ops.append({"op": "link", "link": Link(s, t, l.kind, l.why).__dict__.copy()})
        tmp2 = lib.copy()
        apply_ops(tmp2, ops)
        problems += check_tree(tmp2)
        if len(st.links) > 15:
            warnings.append(f"{len(st.links)} links (more than 15)")
    return ops, problems, warnings


def base_of(by_key, k, kset):
    while by_key[k].parent in kset:
        k = by_key[k].parent
    return by_key[k].parent


def repair(lib: Library, d, st: Subtree, request: str) -> tuple[list[dict], list[str]]:
    """Last resort after the fix-up call: drop broken links and qualify duplicate titles. Logged as warnings."""
    notes = []
    st = st.model_copy(deep=True)
    lib_keys = {title_key(n.title): nid for nid, n in lib.nodes.items()}
    subject = d.topic_title
    for n in st.nodes:
        if title_key(n.title) in lib_keys:
            old = n.title
            n.title = f"{n.title} ({subject})"
            notes.append(f"ERROR-level repair: renamed duplicate '{old}' -> '{n.title}'")
    ops, problems, _ = build_ops(lib, d, Subtree(nodes=st.nodes, links=[]), request)
    if problems:
        raise RuntimeError(f"unrepairable proposal: {problems}")
    ok_links = []
    for l in st.links:
        trial, pr, _ = build_ops(lib, d, Subtree(nodes=st.nodes, links=[*ok_links, l]), request)
        if pr:
            notes.append(f"ERROR-level repair: dropped link {l.src}->{l.dst}: {pr[0]}")
        else:
            ok_links.append(l)
    ops, problems, _ = build_ops(lib, d, Subtree(nodes=st.nodes, links=ok_links), request)
    return ops, notes


# ------------------------------------------------------------------------------------------------ generate

async def generate(lib: Library, d: Locate, text: str, *, effort: str = "medium", label: str = "generate",
                   outline: str | None = None) -> tuple[list[dict], dict]:
    info: dict = {"fixups": 0}
    t0 = time.monotonic()
    outline = outline or lib.outline()
    prompt = (f"Library outline:\n{outline}\n\nExisting cross-links:\n{lib.link_lines()}\n\n"
              f"Placement:\n{placement_brief(lib, d, text)}")
    info["prompt_chars"] = len(prompt)
    st = await llm.structured(label=label, system=GENERATE_SYS, prompt=prompt, schema=Subtree, effort=effort,
                              timeout_s=900)
    ops, problems, warnings = build_ops(lib, d, st, text)
    info["first_problems"] = problems
    if problems:
        info["fixups"] = 1
        fix = (f"{prompt}\n\nYour previous subtree:\n{st.model_dump_json(indent=1)}\n\nIt has these problems. "
               "Return the corrected full subtree:\n- " + "\n- ".join(problems))
        st = await llm.structured(label=f"{label}_fix", system=GENERATE_SYS, prompt=fix, schema=Subtree,
                                  effort="low", timeout_s=900)
        ops, problems, warnings = build_ops(lib, d, st, text)
        info["fix_problems"] = problems
        if problems:
            ops, notes = repair(lib, d, st, text)
            info["repairs"] = notes
    info["warnings"] = warnings
    info["latency_s"] = round(time.monotonic() - t0, 1)
    info["subtree"] = st.model_dump()
    return ops, info


MIN_DEPTH_BELOW = 2  # an explicitly requested topic always ends with at least 2 levels beneath its node


def apply_policies(lib: Library, d: Locate | Single) -> list[str]:
    """Deterministic rules on top of the model's decision; returns what was changed (shown in the preview)."""
    notes = []
    if d.action == "exists" and d.anchor_id in lib.nodes and lib.height(d.anchor_id) < MIN_DEPTH_BELOW:
        d.action = "deepen"
        notes.append(f"exists -> deepen: {lib.path_str(d.anchor_id)} has only {lib.height(d.anchor_id)} level(s) "
                     f"beneath it; a requested topic gets at least {MIN_DEPTH_BELOW}")
    inherited = title_key(" ".join(lib.contexts_on_path(d.anchor_id)))
    ctx = title_key(d.personal_context) if d.personal_context else frozenset()
    if ctx and len(ctx & inherited) / len(ctx) >= 0.8:
        notes.append(f"dropped personal_context {d.personal_context!r}: already stored on an ancestor")
        d.personal_context = ""
    return notes


async def place_two_stage(lib: Library, text: str, *, locate_mode="full", effort_locate="medium",
                          effort_gen="medium") -> tuple[Locate, list[dict], dict]:
    d, linfo = await locate(lib, text, mode=locate_mode, effort=effort_locate)
    info = {"locate": linfo, "raw_action": d.action, "policy": apply_policies(lib, d)}
    if d.action == "exists":
        return d, [], info
    ops, ginfo = await generate(lib, d, text, effort=effort_gen)
    info["generate"] = ginfo
    return d, ops, info


async def place_single(lib: Library, text: str, *, effort="medium") -> tuple[Single, list[dict], dict]:
    t0 = time.monotonic()
    outline = lib.outline()
    prompt = (f"Library outline:\n{outline}\n\nExisting cross-links:\n{lib.link_lines()}\n\n"
              + (lexical_hints(lib, text) + "\n\n" if lib.nodes else "")
              + f"The learner's request:\n<request>{text}</request>")
    s = await llm.structured(label="single", system=SINGLE_SYS, prompt=prompt, schema=Single, effort=effort,
                             timeout_s=900)
    info = {"prompt_chars": len(prompt), "locate_problems": check_locate(lib, s)}
    ops, problems, warnings = ([], [], []) if s.action == "exists" else build_ops(lib, s, s, text)
    info.update(problems=problems, warnings=warnings, latency_s=round(time.monotonic() - t0, 1))
    return s, ops, info


def summarize(lib: Library, d, ops: list[dict]) -> dict:
    """What the preview shows: decision, where, how many nodes, which moves, which cross-links."""
    after = lib.copy()
    apply_ops(after, ops)
    created = [o["id"] for o in ops if o["op"] == "create"]
    root = next((c for c in created if after.nodes[c].parent not in created), None)
    where = (lib.path_str(d.anchor_id) if d.anchor_id in lib.nodes else "(top level)")
    cross = []
    for o in ops:
        if o["op"] == "link":
            l = o["link"]
            cross.append(f"{after.path_str(l['src'])} -{l['kind']}-> {after.path_str(l['dst'])}  [{l['why']}]")
    return {
        "action": d.action, "topic": d.topic_title, "context": d.personal_context, "anchor": where,
        "new_root": after.path_str(root) if root else None, "n_created": len(created),
        "moves": [f"{lib.path_str(o['id'])} -> under {after.nodes[o['to']].title}" for o in ops if o["op"] == "move"],
        "links": cross, "confidence": d.confidence,
        "related": [lib.path_str(r) for r in d.related_ids if r in lib.nodes],
        "alternatives": [a.model_dump() for a in d.alternatives],
        "rationale": d.rationale,
    }
