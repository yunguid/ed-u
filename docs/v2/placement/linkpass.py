"""Cross-subject link pass, run after a placement is applied: retrieve candidate nodes in OTHER subjects for the
new nodes (BM25 + optional local embeddings), then one low-effort Claude call keeps the meaningful links."""
import asyncio, json, sys, time
from pathlib import Path
from pydantic import BaseModel
from edu import llm
from lib import Library, BM25
from place import GenLink

SYSTEM = (Path(__file__).parent / "prompts" / "links.md").read_text()


class Links(BaseModel):
    links: list[GenLink]


def candidates(lib: Library, new: set[str], k_per_node: int = 4, limit: int = 40, embed=None) -> list[str]:
    subjects = {lib.root_of(n) for n in new}
    others = [n for n in lib.nodes if lib.root_of(n) not in subjects]
    score: dict[str, float] = {}
    bm = BM25(lib)
    for n in new:
        q = lib.nodes[n].title + " " + lib.nodes[n].summary
        s = {k: v for k, v in bm.scores(q).items() if k in others}
        top = sorted(s, key=s.get, reverse=True)[:k_per_node]
        mx = max(s.values(), default=1)
        for rank, k in enumerate(top):
            score[k] = max(score.get(k, 0), s[k] / mx)
    if embed is not None:
        import numpy as np
        ids_o = others
        E = embed([" > ".join(lib.path(i)[-2:]) + ". " + lib.nodes[i].summary for i in ids_o])
        Q = embed([lib.nodes[n].title + ". " + lib.nodes[n].summary for n in new])
        E = E / (np.linalg.norm(E, axis=1, keepdims=True) + 1e-9); Q = Q / (np.linalg.norm(Q, axis=1, keepdims=True) + 1e-9)
        S = Q @ E.T
        for row in S:
            for j in row.argsort()[::-1][:k_per_node]:
                score[ids_o[j]] = max(score.get(ids_o[j], 0), float(row[j]))
    return sorted(score, key=score.get, reverse=True)[:limit]


async def link_pass(lib: Library, new: set[str], embed=None, effort="low"):
    cands = candidates(lib, new, embed=embed)
    new_lines = "\n".join(f"{n} {lib.path_str(n)} -- {lib.nodes[n].summary}" for n in sorted(new, key=lambda x: int(x[1:])))
    cand_lines = "\n".join(f"{c} {lib.path_str(c)} -- {lib.nodes[c].summary}" for c in cands)
    prompt = f"New branch:\n{new_lines}\n\nCandidates from other subjects:\n{cand_lines}"
    t0 = time.monotonic()
    out = await llm.structured(label="linkpass", system=SYSTEM, prompt=prompt, schema=Links, effort=effort, timeout_s=600)
    ok = [l for l in out.links if {l.src, l.dst} <= set(lib.nodes) and (l.src in new) != (l.dst in new)]
    return ok, {"candidates": len(cands), "latency_s": round(time.monotonic() - t0, 1), "prompt_chars": len(prompt),
                "dropped": len(out.links) - len(ok)}


async def main():
    lib = Library.load(Path("runs/kc/lib_1.json"))
    embed = None
    if "--embed" in sys.argv:
        from model2vec import StaticModel
        m = StaticModel.from_pretrained("minishlab/potion-base-8M")
        embed = m.encode
    for req in ("Materials science of PLA vs PETG", "Kitchen chemistry", "Jazz harmony"):
        new = {n for n, x in lib.nodes.items() if x.request == req}
        links, info = await link_pass(lib, new, embed=embed)
        print(f"== {req}: {len(links)} links {info}")
        for l in links:
            print(f"   {lib.path_str(l.src)} -{l.kind}-> {lib.path_str(l.dst)}  [{l.why}]")

asyncio.run(main())
