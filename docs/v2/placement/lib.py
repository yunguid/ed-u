"""Prototype library model for ed-u v2 topic placement: one tree (the galaxy) plus soft cross-links.

Tree: every node has at most one parent; level 0 = subject (root). Cross-links: {src, dst, kind, why} with
kind "builds_on" (src builds on dst, a soft prerequisite, never a lock) or "related".
Every mutation is recorded as an op in `ops` so a placement can be previewed as a diff and undone.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_DEPTH = 8  # levels 0..7
LINK_KINDS = ("builds_on", "related")
STOP = {
    "a", "an", "the", "of", "and", "in", "for", "to", "on", "with", "vs", "versus", "how", "is", "are", "what",
    "basics", "basic", "introduction", "intro", "fundamentals", "fundamental", "101", "overview", "essentials",
    "your", "my", "i", "im", "m", "s", "learning", "learn", "about", "depth", "deep", "dive",
}


def _stem(tok: str) -> str:
    for suf, rep in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("es", "e"), ("s", "")):
        if tok.endswith(suf) and len(tok) - len(suf) >= 3 and not tok.endswith("ss"):
            return tok[: len(tok) - len(suf)] + rep
    return tok


def tokens(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", text.casefold())]


def title_key(title: str) -> frozenset[str]:
    """Order-insensitive normalized content words: 'Private equity basics' == 'Private Equity'."""
    toks = {t for t in tokens(title) if t not in STOP}
    return frozenset(toks or tokens(title))


def near_duplicate(a: str, b: str) -> bool:
    ka, kb = title_key(a), title_key(b)
    if ka == kb:
        return True
    if min(len(ka), len(kb)) >= 2 and (ka <= kb or kb <= ka):
        return True
    inter = len(ka & kb)
    return min(len(ka), len(kb)) >= 2 and inter / len(ka | kb) >= 0.67


@dataclass
class Node:
    id: str
    title: str
    summary: str
    parent: str | None
    difficulty: int = 1
    context: str = ""
    request: str = ""


@dataclass
class Link:
    src: str
    dst: str
    kind: str
    why: str = ""


@dataclass
class Library:
    nodes: dict[str, Node] = field(default_factory=dict)
    links: list[Link] = field(default_factory=list)
    next_id: int = 1

    # ---- persistence
    @classmethod
    def load(cls, path: Path) -> Library:
        d = json.loads(Path(path).read_text())
        lib = cls(next_id=d["next_id"])
        lib.nodes = {n["id"]: Node(**n) for n in d["nodes"]}
        lib.next_id = max([lib.next_id, *(int(i[1:]) + 1 for i in lib.nodes)])
        lib.links = [Link(**l) for l in d["links"]]
        return lib

    def save(self, path: Path) -> None:
        Path(path).write_text(json.dumps(
            {"next_id": self.next_id, "nodes": [asdict(n) for n in self.nodes.values()],
             "links": [asdict(l) for l in self.links]}, indent=1))

    def copy(self) -> Library:
        lib = Library(next_id=self.next_id)
        lib.nodes = {k: Node(**asdict(v)) for k, v in self.nodes.items()}
        lib.links = [Link(**asdict(l)) for l in self.links]
        return lib

    # ---- structure
    def children(self, nid: str | None) -> list[str]:
        return [n.id for n in self.nodes.values() if n.parent == nid]

    def roots(self) -> list[str]:
        return self.children(None)

    def ancestors(self, nid: str) -> list[str]:
        out, cur = [], self.nodes[nid].parent
        while cur is not None:
            out.append(cur)
            cur = self.nodes[cur].parent
        return out

    def depth(self, nid: str) -> int:
        return len(self.ancestors(nid))

    def root_of(self, nid: str) -> str:
        a = self.ancestors(nid)
        return a[-1] if a else nid

    def path(self, nid: str) -> list[str]:
        return [self.nodes[i].title for i in reversed(self.ancestors(nid))] + [self.nodes[nid].title]

    def path_str(self, nid: str) -> str:
        return " > ".join(self.path(nid))

    def descendants(self, nid: str) -> list[str]:
        kids = defaultdict(list)
        for n in self.nodes.values():
            kids[n.parent].append(n.id)
        out, stack = [], list(kids[nid])
        while stack:
            c = stack.pop()
            out.append(c)
            stack.extend(kids[c])
        return out

    def height(self, nid: str) -> int:
        """Levels below nid (0 for a leaf)."""
        return max((self.depth(d) - self.depth(nid) for d in self.descendants(nid)), default=0)

    def new_id(self) -> str:
        nid = f"n{self.next_id}"
        self.next_id += 1
        return nid

    # ---- rendering for prompts
    def outline(self, *, expand: set[str] | None = None, collapse_depth: int | None = None,
                root_summaries: bool = True) -> str:
        """Indented `id title` lines. With collapse_depth, nodes deeper than it are hidden unless inside an
        expanded subtree (a node in `expand`, its ancestors' path, and its whole subtree); a hidden branch shows
        `(+N more)` on its last visible node. That is the fisheye view used for large libraries."""
        kids = defaultdict(list)
        for n in self.nodes.values():
            kids[n.parent].append(n.id)
        expand = expand or set()
        open_nodes: set[str] = set()
        for e in expand:
            if e in self.nodes:
                open_nodes.add(e)
                open_nodes.update(self.ancestors(e))
                open_nodes.update(self.descendants(e))
        lines: list[str] = []

        def walk(nid: str, d: int) -> None:
            n = self.nodes[nid]
            line = "  " * d + f"{nid} {n.title}"
            if d == 0 and root_summaries:
                line += f" -- {n.summary}"
            if n.context:
                line += f" [learner context: {n.context}]"
            hidden = collapse_depth is not None and d >= collapse_depth and nid not in open_nodes
            if hidden and kids[nid]:
                line += f" (+{len(self.descendants(nid))} more)"
            lines.append(line)
            if not hidden:
                for c in kids[nid]:
                    walk(c, d + 1)

        for r in kids[None]:
            walk(r, 0)
        return "\n".join(lines) if lines else "(the library is empty)"

    def link_lines(self, ids: set[str] | None = None) -> str:
        out = []
        for l in self.links:
            if ids is None or l.src in ids or l.dst in ids:
                out.append(f"{l.src} -{l.kind}-> {l.dst}  ({self.nodes[l.src].title} -> {self.nodes[l.dst].title})")
        return "\n".join(out) or "(none)"

    def contexts_on_path(self, nid: str | None) -> list[str]:
        if nid is None:
            return []
        return [self.nodes[i].context for i in [nid, *self.ancestors(nid)] if self.nodes[i].context]


# ---------------------------------------------------------------- retrieval (lexical BM25 + tree propagation)

class BM25:
    def __init__(self, lib: Library, k1: float = 1.2, b: float = 0.75):
        self.lib = lib
        self.docs: dict[str, list[str]] = {}
        for nid, n in lib.nodes.items():
            # title x3 + parent path + summary: a node is described by where it sits, not only its words
            self.docs[nid] = tokens(n.title) * 3 + tokens(" ".join(lib.path(nid)[:-1])) + tokens(n.summary)
        self.N = len(self.docs) or 1
        self.avgdl = sum(map(len, self.docs.values())) / self.N if self.docs else 1
        df = Counter(t for d in self.docs.values() for t in set(d))
        self.idf = {t: math.log(1 + (self.N - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = {nid: Counter(d) for nid, d in self.docs.items()}
        self.k1, self.b = k1, b

    def scores(self, query: str) -> dict[str, float]:
        q = [t for t in tokens(query) if t not in STOP]
        out = {}
        for nid, tf in self.tf.items():
            dl = len(self.docs[nid])
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            if s > 0:
                out[nid] = s
        return out


def subtree_relevance(lib: Library, node_scores: dict[str, float], decay: float = 0.7) -> dict[str, float]:
    """Propagate node similarity up the tree: a branch is as relevant as its best descendant, decayed by
    distance, so a query that matches a leaf ('capital gains') makes its whole subject a candidate."""
    rel: dict[str, float] = defaultdict(float)
    for nid, s in node_scores.items():
        rel[nid] = max(rel[nid], s)
        for k, a in enumerate(lib.ancestors(nid), start=1):
            rel[a] = max(rel[a], s * decay ** k)
    return dict(rel)


# ---------------------------------------------------------------- applying a placement as ops (preview + undo)

def apply_ops(lib: Library, ops: list[dict]) -> None:
    for op in ops:
        if op["op"] == "create":
            if op["id"] in lib.nodes:
                raise ValueError(f"create would overwrite existing node {op['id']}")
            lib.nodes[op["id"]] = Node(**op["node"])
            lib.next_id = max(lib.next_id, int(op["id"][1:]) + 1)  # ids are never reused, even after undo
        elif op["op"] == "move":
            lib.nodes[op["id"]].parent = op["to"]
        elif op["op"] == "link":
            lib.links.append(Link(**op["link"]))
        else:
            raise ValueError(op)


def undo_ops(lib: Library, ops: list[dict]) -> None:
    for op in reversed(ops):
        if op["op"] == "create":
            del lib.nodes[op["id"]]
        elif op["op"] == "move":
            lib.nodes[op["id"]].parent = op["from"]
        elif op["op"] == "link":
            lib.links.remove(Link(**op["link"]))


def check_tree(lib: Library) -> list[str]:
    """Whole-library invariants: parents exist, no cycles, depth limit, links valid and builds_on acyclic."""
    problems = []
    for n in lib.nodes.values():
        if n.parent is not None and n.parent not in lib.nodes:
            problems.append(f"{n.id}: parent {n.parent} missing")
    for n in lib.nodes.values():
        seen, cur = {n.id}, n.parent
        while cur is not None and cur in lib.nodes:
            if cur in seen:
                problems.append(f"{n.id}: parent cycle")
                break
            seen.add(cur)
            cur = lib.nodes[cur].parent
        else:
            if len(seen) > MAX_DEPTH:
                problems.append(f"{n.id}: depth {len(seen) - 1} exceeds {MAX_DEPTH - 1}")
    for l in lib.links:
        if l.src not in lib.nodes or l.dst not in lib.nodes:
            problems.append(f"link {l.src}->{l.dst}: endpoint missing")
    g = defaultdict(list)
    for l in lib.links:
        if l.kind == "builds_on":
            g[l.src].append(l.dst)
    state: dict[str, int] = {}

    def cyc(u: str) -> bool:
        state[u] = 1
        for v in g[u]:
            if state.get(v) == 1 or (v not in state and cyc(v)):
                return True
        state[u] = 2
        return False

    if any(u not in state and cyc(u) for u in list(g)):
        problems.append("builds_on links contain a cycle")
    return problems
