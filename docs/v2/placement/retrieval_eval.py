"""Candidate-retrieval recall on the 4.4k-node padded library: BM25 vs a local static embedding model.
Ground truth = the anchor each request was placed at (eval: two-stage run; held-out: locate run), all of which
were judged correct. Recall is measured at node level (anchor in top-k nodes) and subject level (anchor's subject
among top-k subjects by propagated relevance), the latter being what a fisheye outline needs."""
import json, glob, sys, time
import numpy as np
from lib import Library, BM25, subtree_relevance

cases = []
for i in range(10):
    r = json.load(open(f"runs/eval/step{i:02d}.json"))
    lib_i = Library.load(f"runs/full120/lib_{i}.json")
    a = r["summary"]["anchor"]
    anchor = next((n for n in lib_i.nodes if lib_i.path_str(n) == a), None)
    cases.append((r["request"], lib_i, anchor, r["info"]["locate"]))
held = Library.load("runs/eval/lib_10.json")
from scale import padded
held_p = padded(held, json.load(open("runs/distractors.json")), 120)
for f in sorted(glob.glob("runs/heldout/r*.json")):
    r = json.load(open(f))
    cases.append((r["request"], held_p, r["decision"]["anchor_id"], None))

from model2vec import StaticModel
t0 = time.time()
model = StaticModel.from_pretrained("minishlab/potion-base-8M")
print("model load", round(time.time() - t0, 1), "s")

def emb_scores(lib, text):
    ids = list(lib.nodes)
    docs = [" > ".join(lib.path(i)[-3:]) for i in ids]  # title with its 2 nearest ancestors
    t = time.time()
    E = model.encode(docs)
    enc_ms = (time.time() - t) * 1000
    q = model.encode([text])[0]
    E = E / (np.linalg.norm(E, axis=1, keepdims=True) + 1e-9); q = q / (np.linalg.norm(q) + 1e-9)
    s = E @ q
    return {i: float(v) for i, v in zip(ids, s) if v > 0}, enc_ms

K_NODE, K_SUBJ = 10, 3
rows = []
for text, lib, anchor, _ in cases:
    if anchor is None:
        rows.append((text, "new_subject (no anchor)")); continue
    subj = lib.root_of(anchor)
    res = {}
    for name, fn in (("bm25", lambda: (BM25(lib).scores(text), 0)), ("emb", lambda: emb_scores(lib, text))):
        sc, ms = fn()
        top_nodes = sorted(sc, key=sc.get, reverse=True)[:K_NODE]
        rel = subtree_relevance(lib, sc)
        top_subj = sorted([r for r in lib.roots() if r in rel], key=rel.get, reverse=True)[:K_SUBJ]
        # anchor counts as found at node level if it or a node in its subtree/ancestor chain is in top-k
        near = {anchor, *lib.descendants(anchor)} | ({lib.nodes[anchor].parent} if lib.nodes[anchor].parent else set())
        res[name] = (bool(near & set(top_nodes)), subj in top_subj, round(ms))
    rows.append((text, lib.path_str(anchor), res))
for r in rows: print(r)
for name in ("bm25", "emb"):
    got = [r[2][name] for r in rows if len(r) == 3]
    print(name, "node@10:", sum(g[0] for g in got), "/", len(got), " subject@3:", sum(g[1] for g in got), "/", len(got))
