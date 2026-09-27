import json, glob, statistics as st, sys
from collections import defaultdict
from lib import Library

EXP = json.load(open("expected.json"))
E = {e["text"]: e for e in EXP["eval"] + EXP["heldout"]}


def verdict(text, action, anchor_path, moved=()):
    e = E[text]
    ap = (anchor_path or "").lower()
    if action in e["accept"]:
        for group in e.get("path_keywords", []):
            if not any(k in ap for k in group):
                return "disagree"
        for m in e.get("must_move", []):
            if not any(m in x.lower() for x in moved):
                return "disagree"
        return "agree"
    if action in e.get("partial", []):
        return "partial"
    return "disagree"


def load_runs(d):
    out = {}
    for f in sorted(glob.glob(d + "/r*.json")):
        r = json.load(open(f))
        if "decision" in r:
            out[r["request"]] = dict(raw=r["info"].get("raw_action", r["decision"]["action"]),
                                     action=r["decision"]["action"], anchor=r["anchor_path"], moved=r["moved"],
                                     conf=r["decision"]["confidence"], latency=r["info"]["latency_s"],
                                     rounds=r["info"]["rounds"], chars=r["info"]["prompt_chars"],
                                     nodes=r.get("library_nodes"))
        else:  # single
            s = r["summary"]
            out[r["request"]] = dict(raw=s["action"], action=s["action"],
                                     anchor=None if s["anchor"] == "(top level)" else s["anchor"],
                                     moved=[m.split(" -> ")[0] for m in s["moves"]], conf=s["confidence"],
                                     latency=r["info"]["latency_s"], n_created=s["n_created"],
                                     problems=r["info"]["problems"])
    return out


# ---- B (two-stage, applied)
B = {}
for f in sorted(glob.glob("runs/eval/step*.json")):
    r = json.load(open(f))
    s = r["summary"]
    lib_after = Library.load(f"runs/eval/lib_{r['i'] + 1}.json")
    new = {n for n, x in lib_after.nodes.items() if x.request == r["request"]}
    cross_subj = [l for l in r["summary"]["links"]]
    calls = {c["label"]: c for c in r["calls"] if not c["label"].startswith("distr")}
    B[r["request"]] = dict(raw=r["info"]["locate"].get("raw_action", s["action"]), action=s["action"],
                           anchor=None if s["anchor"] == "(top level)" else s["anchor"], moved=[m.split(" -> ")[0] for m in s["moves"]],
                           conf=s["confidence"], n_created=s["n_created"], links=len(s["links"]),
                           locate_s=calls.get("locate_full", {}).get("duration_s"),
                           gen_s=sum(c["duration_s"] for k, c in calls.items() if k.startswith("generate")),
                           fix=r["info"].get("generate", {}).get("fixups", 0), new_root=s["new_root"],
                           locate_tokens=calls.get("locate_full", {}).get("prompt_tokens"),
                           gen_tokens=calls.get("generate", {}).get("prompt_tokens"),
                           lib_nodes=r["library_nodes_before"], wall=r["wall_s"])
    # cross-subject links touching the new nodes or the anchor
    anchor_id = next((n for n in lib_after.nodes if lib_after.path_str(n) == s["anchor"]), None)
    touch = new | ({anchor_id} if anchor_id else set())
    xs = [(lib_after.path_str(l.src), lib_after.path_str(l.dst)) for l in lib_after.links
          if (l.src in touch or l.dst in touch) and lib_after.root_of(l.src) != lib_after.root_of(l.dst)]
    B[r["request"]]["cross_subject_links"] = xs

runs = {"B two-stage (applied)": B}
for name, d in [("A single-call", "runs/single"), ("locate repeat medium", "runs/rep_medium"),
                ("locate repeat high", "runs/rep_high"), ("full @~1.8k nodes", "runs/full40"),
                ("full @~4.4k nodes", "runs/full120"), ("fisheye @~4.4k", "runs/fish120"),
                ("descent+hints @~4.4k", "runs/desc120"), ("descent no hints @~4.4k", "runs/desc120_nohints"),
                ("held-out (full, lib_10)", "runs/heldout")]:
    runs[name] = load_runs(d)

print("=== accuracy (raw model decision / after policy)")
for name, R in runs.items():
    vr = [verdict(t, x["raw"], x["anchor"], x["moved"]) for t, x in R.items()]
    vp = [verdict(t, x["action"], x["anchor"], x["moved"]) if name != "B two-stage (applied)" or True else None for t, x in R.items()]
    lat = [x.get("latency") or x.get("locate_s") for x in R.values()]
    print(f"{name:28s} raw agree {vr.count('agree')}/{len(vr)} (partial {vr.count('partial')})   "
          f"policy agree {vp.count('agree')}/{len(vp)}   latency median {st.median(lat):.1f} s max {max(lat):.1f} s")
    for t, x in R.items():
        v1 = verdict(t, x["raw"], x["anchor"], x["moved"])
        if v1 != "agree":
            print(f"     {v1}: {t!r} -> {x['raw']} @ {x['anchor']} moved={x['moved']}")

print("\n=== decision stability across the 9 locate variants of each eval request")
reqs = [e["text"] for e in EXP["eval"]]
for t in reqs:
    ds = defaultdict(list)
    for name, R in runs.items():
        if t in R:
            x = R[t]
            ds[(x["raw"], (x["anchor"] or "top").split(" > ")[-1])].append(name.split(" ")[0] + ("" if "@" not in name else name[name.index("@"):]))
    confs = [round(R[t]["conf"], 2) for R in runs.values() if t in R]
    print(f"{t!r}: {len(ds)} distinct; conf {min(confs)}-{max(confs)}")
    for k, v in ds.items():
        print(f"     {k}: {len(v)}")

print("\n=== B per request")
for t, x in B.items():
    print(json.dumps({"request": t, **{k: x[k] for k in ("raw", "action", "anchor", "new_root", "moved", "n_created", "links", "locate_s", "gen_s", "fix", "wall", "conf", "lib_nodes", "locate_tokens", "gen_tokens")},
                      "verdict_raw": verdict(t, x["raw"], x["anchor"], x["moved"]),
                      "cross_subject_links": x["cross_subject_links"]}))
