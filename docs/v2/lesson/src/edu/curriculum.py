"""Propose new prerequisite-graph nodes with Claude (web research allowed).

Proposal shape by direction:
- "topic": a new focus node plus its prerequisites (4-10 nodes); `focus_key` is the new focus node's key.
  When an existing node n<id> already covers the topic, the shape is that of "prereqs" for n<id>.
- "prereqs": new prerequisites of existing node n<id>, plus one entry keyed "n<id>" whose `prereq_keys`
  lists the prerequisites to add to that existing node (it is not a new node); `focus_key` is "n<id>".
- "deeper": new nodes that build on existing node n<id> (each reaches it through `prereq_keys`);
  `focus_key` is "n<id>".
"""

from pathlib import Path
from typing import Literal

from edu import llm
from edu.graph import EXISTING_KEY
from edu.schemas import CurriculumProposal

_SYSTEM = (Path(__file__).parent / "prompts" / "curriculum.md").read_text()


class CurriculumError(Exception):
    """Claude's proposal was structurally invalid even after one fix-up call."""


def _graph_listing(graph_snapshot: dict) -> str:
    nodes = graph_snapshot.get("nodes", [])
    if not nodes:
        return "The graph is empty."
    lines = []
    for n in nodes:
        state = f" [{n['state']}]" if n.get("state") else ""
        lines.append(f"n{n['id']}: {n['title']} - {n.get('summary') or ''}{state}")
    edges = [f"n{e['src']} -> n{e['dst']}" for e in graph_snapshot.get("edges", [])]
    return "Existing nodes:\n" + "\n".join(lines) + "\n\nExisting edges (prerequisite -> dependent):\n" + (
        "\n".join(edges) or "(none)"
    )


def _request(focus_text: str | None, node_id: int | None, direction: str, graph_snapshot: dict) -> str:
    if direction == "topic":
        return (
            f"The learner wants to learn: {focus_text}\n\n"
            "If an existing node already covers this topic (the same concept, even under another name), do not "
            "propose it again: `focus_key` is its n<id>. Include one entry keyed with that n<id> (copy its title "
            "and summary) whose prereq_keys lists the prerequisites to add to it, main prerequisite first, and "
            "propose only the prerequisites the graph is missing, at most 8 new nodes; existing edges need not "
            "be repeated.\n\n"
            "Otherwise, propose a new focus node for this topic plus the prerequisite concepts needed to "
            "understand it, 4 to 10 new nodes in total including the focus node, decomposed trunk first. Existing "
            "nodes that cover a prerequisite are linked with n<id> and do not count toward the total. If the "
            "request is broader than one lesson, make the focus node the central concept and keep the rest as its "
            "prerequisites. `focus_key` is the key of the new focus node."
        )
    node = next((n for n in graph_snapshot.get("nodes", []) if n["id"] == node_id), None)
    if node is None:
        raise CurriculumError(f"node {node_id} is not in the graph snapshot")
    target = f"n{node_id} ({node['title']})"
    extra = f"\n\nThe learner adds: {focus_text}" if focus_text else ""
    if direction == "prereqs":
        return (
            f"Find the prerequisites that {target} is missing: the concepts a learner must understand first "
            "that the graph does not already contain. Propose 1 to 5 new nodes, plus the prerequisites those "
            "need that are also missing, at most 8 new nodes in total. Also include one entry with key "
            f"\"n{node_id}\" (copy its title and summary) whose prereq_keys lists the prerequisites to add to "
            f"it, main prerequisite first; existing edges need not be repeated. `focus_key` is \"n{node_id}\"."
            + extra
        )
    return (
        f"Propose 2 to 5 new nodes that build directly on {target}: the natural next concepts a learner would "
        f"study after mastering it, going deeper into the same subject. Each new node lists \"n{node_id}\" in "
        "prereq_keys (first when it is the main prerequisite) or builds on another new node that does, and may "
        f"list other existing nodes it needs. `focus_key` is \"n{node_id}\"." + extra
    )


def check_proposal(
    proposal: CurriculumProposal, *, node_id: int | None, direction: str, graph_snapshot: dict
) -> list[str]:
    """Structural problems: unknown or duplicate keys, cycles, a wrong focus key."""
    problems: list[str] = []
    existing = {f"n{n['id']}" for n in graph_snapshot.get("nodes", [])}
    keys = [n.key for n in proposal.nodes]
    if direction == "topic":
        target = proposal.focus_key if proposal.focus_key in existing else None
    else:
        target = f"n{node_id}"
    entry = None if direction == "deeper" else target
    for key in {k for k in keys if keys.count(k) > 1}:
        problems.append(f"duplicate key {key!r}")
    for key in keys:
        if EXISTING_KEY.fullmatch(key) and key not in existing:
            problems.append(f"key {key!r} has the n<id> form of an existing node, but there is no node {key}; "
                            "give a new node a slug key")
        elif key in existing and key != entry:
            problems.append(f"key {key!r} is an existing node; link to it in prereq_keys instead of proposing it")
    known = set(keys) | existing
    for n in proposal.nodes:
        for p in n.prereq_keys:
            if p not in known:
                problems.append(f"{n.key}: prerequisite {p!r} is neither a proposed key nor an existing node")
            if p == n.key:
                problems.append(f"{n.key}: lists itself as a prerequisite")
    if direction == "topic":
        if target is None and proposal.focus_key not in keys:
            problems.append(
                f"focus_key {proposal.focus_key!r} must be the key of the new focus node or the n<id> of the "
                "existing node that covers the topic"
            )
    elif proposal.focus_key != target:
        problems.append(f"focus_key must be {target!r}")
    if entry is not None and entry not in keys:
        problems.append(f"include an entry keyed {entry!r} listing the prerequisites to add to it")
    if direction == "deeper" and not any(target in n.prereq_keys for n in proposal.nodes):
        problems.append(f"no new node lists {target!r} as a prerequisite")
    if entry is None and not any(k not in existing for k in keys):
        problems.append("propose at least one new node")

    graph = {n.key: [p for p in n.prereq_keys if p in keys] for n in proposal.nodes}
    state: dict[str, int] = {}

    def visit(key: str) -> bool:
        state[key] = 1
        for p in graph.get(key, []):
            if state.get(p) == 1 or (p not in state and visit(p)):
                return True
        state[key] = 2
        return False

    if any(k not in state and visit(k) for k in graph):
        problems.append("the proposal has a prerequisite cycle")
    return problems


async def propose(
    *,
    focus_text: str | None,
    node_id: int | None,
    direction: Literal["topic", "prereqs", "deeper"],
    graph_snapshot: dict,
) -> CurriculumProposal:
    """Ask Claude for new nodes around `focus_text` (direction "topic") or around node `node_id`."""
    prompt = f"{_graph_listing(graph_snapshot)}\n\nRequest:\n{_request(focus_text, node_id, direction, graph_snapshot)}"
    proposal = await llm.structured(
        label="curriculum", system=_SYSTEM, prompt=prompt, schema=CurriculumProposal, effort="high", web=True,
        interactive=True,
    )
    problems = check_proposal(proposal, node_id=node_id, direction=direction, graph_snapshot=graph_snapshot)
    if not problems:
        return proposal
    fix_prompt = (
        f"{prompt}\n\nYour previous proposal:\n{proposal.model_dump_json(indent=1)}\n\n"
        "It has these structural problems. Return the corrected full proposal:\n- " + "\n- ".join(problems)
    )
    proposal = await llm.structured(
        label="curriculum_fix", system=_SYSTEM, prompt=fix_prompt, schema=CurriculumProposal, effort="medium",
        interactive=True,
    )
    problems = check_proposal(proposal, node_id=node_id, direction=direction, graph_snapshot=graph_snapshot)
    if problems:
        raise CurriculumError("invalid curriculum proposal: " + "; ".join(problems))
    return proposal
