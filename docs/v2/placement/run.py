"""Run placements and record everything a report needs.

  run.py seq <out_dir> <lib_in|-> <request>...     two-stage placements applied in order (lib_i.json saved per step)
  run.py single <lib_in> <request> <out.json>       approach A on one library state (not applied)
  run.py locate <mode> <lib_in> <request> <out.json> [effort]   locate only (full | fisheye | descent)
"""
import asyncio, json, sys, time
from pathlib import Path
from edu import config
from lib import Library, apply_ops
import place


def calls_since(n0: int) -> list[dict]:
    lines = config.LLM_LOG.read_text().splitlines() if config.LLM_LOG.exists() else []
    return [json.loads(l) for l in lines[n0:]]


def log_len() -> int:
    return len(config.LLM_LOG.read_text().splitlines()) if config.LLM_LOG.exists() else 0


def tok(c: dict) -> int:
    return (c.get("input_tokens") or 0) + (c.get("cache_read_input_tokens") or 0) + (c.get("cache_creation_input_tokens") or 0)


async def seq(out: Path, lib_in: str, requests: list[str]):
    out.mkdir(parents=True, exist_ok=True)
    lib = Library() if lib_in == "-" else Library.load(Path(lib_in))
    start = len(list(out.glob("step*.json")))
    for i, text in enumerate(requests, start=start):
        lib.save(out / f"lib_{i}.json")
        n0 = log_len()
        t0 = time.monotonic()
        d, ops, info = await place.place_two_stage(lib, text)
        summ = place.summarize(lib, d, ops)
        apply_ops(lib, ops)
        calls = calls_since(n0)
        rec = {"i": i, "request": text, "summary": summ, "info": info, "wall_s": round(time.monotonic() - t0, 1),
               "calls": [{k: c.get(k) for k in ("label", "duration_s", "output_tokens")} | {"prompt_tokens": tok(c)} for c in calls],
               "library_nodes_before": len(Library.load(out / f"lib_{i}.json").nodes), "library_nodes_after": len(lib.nodes)}
        (out / f"step{i:02d}.json").write_text(json.dumps(rec, indent=1))
        lib.save(out / f"lib_{i + 1}.json")
        print(f"[{i}] {text!r}: {summ['action']} @ {summ['anchor']} -> {summ['new_root']} "
              f"+{summ['n_created']} nodes, {len(summ['links'])} links, moves={summ['moves']} "
              f"({rec['wall_s']} s)", flush=True)


async def single(lib_in: str, text: str, out: str):
    lib = Library.load(Path(lib_in))
    n0 = log_len()
    s, ops, info = await place.place_single(lib, text)
    summ = place.summarize(lib, s, ops)
    calls = calls_since(n0)
    rec = {"request": text, "summary": summ, "info": info,
           "calls": [{k: c.get(k) for k in ("label", "duration_s", "output_tokens")} | {"prompt_tokens": tok(c)} for c in calls],
           "raw": s.model_dump()}
    Path(out).write_text(json.dumps(rec, indent=1))
    print(f"single {text!r}: {summ['action']} @ {summ['anchor']} +{summ['n_created']} problems={info['problems'][:3]} ({info['latency_s']} s)")


async def locate_only(mode: str, lib_in: str, text: str, out: str, effort: str = "medium", label: str = "locate"):
    lib = Library.load(Path(lib_in))
    n0 = log_len()
    d, info = await place.locate(lib, text, mode=mode, effort=effort, label=label)
    raw_action = d.action
    info["policy"] = place.apply_policies(lib, d)
    info["raw_action"] = raw_action
    calls = [c for c in calls_since(n0) if c["label"].startswith(label + "_")]
    rec = {"request": text, "mode": mode, "effort": effort, "decision": d.model_dump(), "info": info,
           "anchor_path": lib.path_str(d.anchor_id) if d.anchor_id in lib.nodes else None,
           "moved": [lib.path_str(c) for c in d.umbrella_child_ids if c in lib.nodes],
           "related": [lib.path_str(r) for r in d.related_ids if r in lib.nodes],
           "calls": [{k: c.get(k) for k in ("label", "duration_s", "output_tokens")} | {"prompt_tokens": tok(c)} for c in calls],
           "library_nodes": len(lib.nodes)}
    Path(out).write_text(json.dumps(rec, indent=1))
    print(f"locate[{mode}/{effort}] {text!r}: {d.action} @ {rec['anchor_path']} moved={rec['moved']} ({info['latency_s']} s, rounds={info['rounds']})")


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    if cmd == "seq":
        asyncio.run(seq(Path(args[0]), args[1], args[2:]))
    elif cmd == "single":
        asyncio.run(single(*args))
    elif cmd == "locate":
        asyncio.run(locate_only(*args))
