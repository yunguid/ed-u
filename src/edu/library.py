"""An in-memory view of one learner's library, built from store rows, for placement prompts and validation.

- Node ids are the store's integer ids; prompts show them as `n<id>` (NODE_REF). While a placement is validated,
  its not-yet-created nodes live in a simulated copy (`simulate`) under their string keys.
- `outline()` is the full indented outline (one `n<id> Title` line per node, children in `ord` order); subjects
  carry their summary, and any node with stored learner context shows it. There is no collapsed (fisheye) view.
- Titles compare by `title_key`: casefolded, lightly stemmed content words without stopwords (basics, intro,
  fundamentals, "in depth", ...), order-insensitive, so "Private equity basics" == "Private Equity".
- Retrieval is lexical: BM25 over title (x3) + ancestor path + summary.
- `check_tree` lists whole-library invariant violations: missing parents, parent cycles, depth beyond
  MAX_DEPTH - 1 (levels 0-7), missing link endpoints, builds_on cycles.
"""

import functools
import math
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

MAX_DEPTH = 8  # levels 0..7
NODE_REF = re.compile(r"n(\d+)")
STOP = {
    "a", "an", "the", "of", "and", "in", "for", "to", "on", "with", "vs", "versus", "how", "is", "are", "what",
    "basics", "basic", "introduction", "intro", "fundamentals", "fundamental", "101", "overview", "essentials",
    "your", "my", "i", "im", "m", "s", "learning", "learn", "about", "depth", "deep", "dive",
}

NodeId = int | str  # str: a key of a node that a placement has not created yet


@functools.lru_cache(maxsize=4096)  # a library's vocabulary is small; stemming every token of every node dominated BM25
def _stem(tok: str) -> str:
    for suf, rep in (
        ("ies", "y"),
        ("sses", "ss"),
        ("ches", "ch"),
        ("shes", "sh"),
        ("xes", "x"),
        ("zes", "z"),
        ("ing", ""),
        ("ed", ""),
        ("es", "e"),
        ("s", ""),
    ):
        if tok.endswith(suf) and len(tok) - len(suf) >= 3 and not tok.endswith("ss"):
            return tok[: len(tok) - len(suf)] + rep
    return tok


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def tokens(text: str) -> list[str]:
    return [_stem(t) for t in _words(text)]


def content_tokens(text: str) -> list[str]:
    """tokens() without stopwords. A word is one when it or its stem is in STOP: 'essentials' stems to 'essential'
    and 'versus' to 'versu', neither of which is listed, while 'essential' itself stays a content word."""
    return [s for w in _words(text) if w not in STOP and (s := _stem(w)) not in STOP]


def title_key(title: str) -> frozenset[str]:
    """Order-insensitive normalized content words: 'Private equity basics' == 'Private Equity'."""
    return frozenset(content_tokens(title) or tokens(title))


def ref(node_id: NodeId) -> str:
    """How a prompt names a node: n<id> for a stored node, the key itself for a new one."""
    return f"n{node_id}" if isinstance(node_id, int) else node_id


@dataclass
class Node:
    id: NodeId
    parent: NodeId | None
    title: str
    summary: str = ""
    difficulty: int = 2
    context: str = ""  # the learner_context stored on this node


@dataclass
class Link:
    src: NodeId
    dst: NodeId
    kind: str
    why: str = ""


class Library:
    def __init__(self, nodes: list[Node], links: list[Link]):
        self.nodes: dict[NodeId, Node] = {n.id: n for n in nodes}
        self.links = links
        self.kids: dict[NodeId | None, list[NodeId]] = defaultdict(list)
        for n in nodes:  # in the given order, which is sibling order
            self.kids[n.parent].append(n.id)

    @classmethod
    def load(cls, conn: sqlite3.Connection, user_id: int) -> "Library":
        nodes = [
            Node(r["id"], r["parent_id"], r["title"], r["summary"], r["difficulty"], r["learner_context"])
            for r in conn.execute(
                "SELECT id, parent_id, title, summary, difficulty, learner_context FROM nodes WHERE user_id = ?"
                " ORDER BY parent_id, ord, id",
                (user_id,),
            )
        ]
        links = [
            Link(r["src_id"], r["dst_id"], r["kind"], r["why"])
            for r in conn.execute(
                "SELECT l.src_id, l.dst_id, l.kind, l.why FROM links l JOIN nodes n ON n.id = l.src_id AND n.user_id = ?"
                " ORDER BY l.id",
                (user_id,),
            )
        ]
        return cls(nodes, links)

    def simulate(self, ops: list[dict]) -> "Library":
        """A copy with store-style ops applied: create (under its key), move, link (ids or keys)."""
        nodes = {i: replace(n) for i, n in self.nodes.items()}
        links = list(self.links)
        for op in ops:
            if op["op"] == "create":
                nodes[op["key"]] = Node(op["key"], op["parent"], op["title"], op.get("summary", ""),
                                        op.get("difficulty", 2), op.get("learner_context", ""))
            elif op["op"] == "move":
                nodes[op["id"]].parent = op["to"]
            elif op["op"] == "link":
                links.append(Link(op["src"], op["dst"], op["kind"], op.get("why", "")))
        return Library(list(nodes.values()), links)

    # ---- structure

    def children(self, nid: NodeId | None) -> list[NodeId]:
        return self.kids.get(nid, [])

    def roots(self) -> list[NodeId]:
        return self.children(None)

    def ancestors(self, nid: NodeId) -> list[NodeId]:
        """Parent first, root last."""
        out: list[NodeId] = []
        seen: set[NodeId] = {nid}
        cur = self.nodes[nid].parent
        while cur is not None and cur not in seen and cur in self.nodes:
            seen.add(cur)
            out.append(cur)
            cur = self.nodes[cur].parent
        return out

    def depth(self, nid: NodeId) -> int:
        return len(self.ancestors(nid))

    def root_of(self, nid: NodeId) -> NodeId:
        up = self.ancestors(nid)
        return up[-1] if up else nid

    def path(self, nid: NodeId) -> list[str]:
        return [self.nodes[i].title for i in reversed(self.ancestors(nid))] + [self.nodes[nid].title]

    def path_str(self, nid: NodeId) -> str:
        return " > ".join(self.path(nid))

    def descendants(self, nid: NodeId) -> list[NodeId]:
        out, stack = [], list(self.children(nid))
        while stack:
            c = stack.pop()
            out.append(c)
            stack.extend(self.children(c))
        return out

    def height(self, nid: NodeId) -> int:
        """Levels below nid (0 for a leaf)."""
        base = self.depth(nid)
        return max((self.depth(d) - base for d in self.descendants(nid)), default=0)

    def contexts_on_path(self, nid: NodeId | None) -> list[str]:
        """Learner context stored on nid and its ancestors, nearest first."""
        if nid is None:
            return []
        return [self.nodes[i].context for i in [nid, *self.ancestors(nid)] if self.nodes[i].context]

    # ---- rendering for prompts

    def outline(self) -> str:
        lines: list[str] = []

        def walk(nid: NodeId, d: int) -> None:
            n = self.nodes[nid]
            line = "  " * d + f"{ref(nid)} {n.title}"
            if d == 0:
                line += f" -- {n.summary}"
            if n.context:
                line += f" [learner context: {n.context}]"
            lines.append(line)
            for c in self.children(nid):
                walk(c, d + 1)

        for r in self.roots():
            walk(r, 0)
        return "\n".join(lines) if lines else "(the library is empty)"

    def link_lines(self) -> str:
        return "\n".join(
            f"{ref(l.src)} -{l.kind}-> {ref(l.dst)}  ({self.nodes[l.src].title} -> {self.nodes[l.dst].title})"
            for l in self.links
        ) or "(none)"


class BM25:
    def __init__(self, lib: Library, k1: float = 1.2, b: float = 0.75):
        # title x3 + ancestor path + summary: a node is described by where it sits, not only its words
        self.docs = {nid: tokens(n.title) * 3 + tokens(" ".join(lib.path(nid)[:-1])) + tokens(n.summary)
                     for nid, n in lib.nodes.items()}
        self.doc_len = {nid: len(d) for nid, d in self.docs.items()}
        self._order = {nid: i for i, nid in enumerate(self.docs)}
        self.n_docs = len(self.docs) or 1
        self.avgdl = (sum(self.doc_len.values()) / self.n_docs) or 1.0
        postings: dict[str, list[tuple[NodeId, int]]] = defaultdict(list)
        self.tf: dict[NodeId, Counter[str]] = {}
        for nid, d in self.docs.items():
            counts = Counter(d)
            self.tf[nid] = counts
            for term, f in counts.items():
                postings[term].append((nid, f))
        self.postings: dict[str, list[tuple[NodeId, int]]] = dict(postings)
        self.idf = {
            t: math.log(1 + (self.n_docs - len(plist) + 0.5) / (len(plist) + 0.5))
            for t, plist in self.postings.items()
        }
        self.k1, self.b = k1, b

    def scores(self, query: str) -> dict[NodeId, float]:
        q = content_tokens(query)
        if not q or self.avgdl <= 0:
            return {}
        raw: dict[NodeId, float] = {}
        k1, b, avgdl = self.k1, self.b, self.avgdl
        doc_len = self.doc_len
        for t in q:
            plist = self.postings.get(t)
            if not plist:
                continue
            idf = self.idf[t]
            for nid, f in plist:
                dl = doc_len[nid]
                s = idf * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / avgdl))
                if s > 0:
                    raw[nid] = raw.get(nid, 0.0) + s
        if len(raw) <= 1:
            return raw
        return dict(sorted(raw.items(), key=lambda item: self._order[item[0]]))


def check_tree(lib: Library) -> list[str]:
    """Whole-library invariants: parents exist, no cycles, depth limit, link endpoints exist, builds_on acyclic."""
    problems = []
    for n in lib.nodes.values():
        if n.parent is not None and n.parent not in lib.nodes:
            problems.append(f"{ref(n.id)}: parent {ref(n.parent)} missing")
    for n in lib.nodes.values():
        seen, cur = {n.id}, n.parent
        while cur is not None and cur in lib.nodes:
            if cur in seen:
                problems.append(f"{ref(n.id)}: parent cycle")
                break
            seen.add(cur)
            cur = lib.nodes[cur].parent
        else:
            if len(seen) > MAX_DEPTH:
                problems.append(f"{ref(n.id)}: depth {len(seen) - 1} exceeds {MAX_DEPTH - 1}")
    for l in lib.links:
        if l.src not in lib.nodes or l.dst not in lib.nodes:
            problems.append(f"link {ref(l.src)}->{ref(l.dst)}: endpoint missing")
    graph = defaultdict(list)
    for l in lib.links:
        if l.kind == "builds_on":
            graph[l.src].append(l.dst)
    state: dict[NodeId, int] = {}

    def cyclic(u: NodeId) -> bool:
        state[u] = 1
        for v in graph[u]:
            if state.get(v) == 1 or (v not in state and cyclic(v)):
                return True
        state[u] = 2
        return False

    if any(u not in state and cyclic(u) for u in list(graph)):
        problems.append("builds_on links contain a cycle")
    return problems
