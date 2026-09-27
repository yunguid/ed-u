"""Run many locate-only / single-call jobs concurrently (bounded), each writing one JSON.

  batch.py locate <mode> <size|0> <out_dir> [effort]   locate on each eval state (padded with <size> distractor subjects)
  batch.py single <out_dir>                            approach A on each eval state
  batch.py heldout <lib> <out_dir> <req>...            locate (full) on one library for held-out requests
"""
import asyncio, json, sys, time
from pathlib import Path
import run
from lib import Library
from scale import padded
import place

EVAL = json.load(open("expected.json"))["eval"]
SEM = asyncio.Semaphore(3)


async def job(fn, *a):
    async with SEM:
        try:
            await fn(*a)
        except Exception as e:  # recorded, not hidden: the batch reports it
            print("FAILED", a[:3], type(e).__name__, str(e)[:300], flush=True)


async def main():
    cmd, *args = sys.argv[1:]
    jobs = []
    if cmd == "locate":
        mode, size, out = args[0], int(args[1]), Path(args[2])
        effort = args[3] if len(args) > 3 else "medium"
        out.mkdir(parents=True, exist_ok=True)
        dis = json.load(open("runs/distractors.json"))
        for i, e in enumerate(EVAL):
            lib_path = Path(f"runs/eval/lib_{i}.json")
            if size:
                p = out / f"lib_{i}.json"
                padded(Library.load(lib_path), dis, size).save(p)
                lib_path = p
            jobs.append(job(run.locate_only, mode, str(lib_path), e["text"], str(out / f"r{i:02d}.json"), effort,
                            f"{out.name}_{i:02d}"))
    elif cmd == "single":
        out = Path(args[0]); out.mkdir(parents=True, exist_ok=True)
        for i, e in enumerate(EVAL):
            jobs.append(job(run.single, f"runs/eval/lib_{i}.json", e["text"], str(out / f"r{i:02d}.json")))
    elif cmd == "heldout":
        lib_path, out, reqs = args[0], Path(args[1]), args[2:]
        out.mkdir(parents=True, exist_ok=True)
        for i, r in enumerate(reqs):
            jobs.append(job(run.locate_only, "full", lib_path, r, str(out / f"r{i:02d}.json"), "medium",
                            f"{out.name}_{i:02d}"))
    t0 = time.monotonic()
    await asyncio.gather(*jobs)
    print("batch done in", round(time.monotonic() - t0, 1), "s")

asyncio.run(main())
