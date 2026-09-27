"""Dry-run a rendered scene in the sandbox with EdScene.sentence instrumented; report how each sentence's animation
start relates to the moment its first word is spoken (at the render's frame rate)."""
import asyncio, json, shutil, sys, tempfile
from pathlib import Path
from edu.render import runner

WRAPPER = '''import json, sys
import edscene, probe_runner
orig = edscene.EdScene.sentence
log = []
def recorded(self, n):
    called = self.time - self._beat_start
    target = [s["start"] for s in self._beat_spec["sentences"]][n - 1]
    s = orig(self, n)
    log.append({"beat": self._open_beat, "n": n, "called": called, "target": target,
                "start": self.time - self._beat_start, "s": s})
    return s
edscene.EdScene.sentence = recorded
probe_runner.main(sys.argv[1])
open("sync.json", "w").write(json.dumps(log))
'''
src, cls = Path(sys.argv[1]).resolve(), sys.argv[2]
work = Path(tempfile.mkdtemp(dir=src.parent, prefix="sync-"))
for name in ("scene.py", "beats.json"):
    shutil.copy(src / name, work / name)
beats = json.loads((work / "beats.json").read_text())
for b in beats["beats"]:
    b["audio"] = str((src / b["audio"]).resolve())
(work / "beats.json").write_text(json.dumps(beats))
runner._prepare(work)
(work / "sync_probe.py").write_text(WRAPPER)
code, out = asyncio.run(runner._sandboxed(work, ["sync_probe.py", cls], 300))
log = json.loads((work / "sync.json").read_text())
fps = beats["fps"]
per_beat = {}
for r in log:
    per_beat.setdefault(r["beat"], []).append(r["n"])
n_sent = {b["id"]: len(b["sentences"]) for b in beats["beats"]}
used = sum(len(v) for v in per_beat.values())
late = [r for r in log if r["called"] > r["target"] + 1e-6]
early = [r["start"] - r["target"] for r in log if r["called"] <= r["target"] + 1e-6]
print(f"{src}: {used} of {sum(n_sent.values())} sentences synced with self.sentence(n); "
      f"beats with no sentence() calls: {[b for b in n_sent if b not in per_beat]}")
if early:
    print(f"  on time: {len(early)}; animation start minus first word: min {1000*min(early):.1f} ms, max {1000*max(early):.1f} ms (1 frame = {1000/fps:.1f} ms)")
for r in late:
    print(f"  late: {r['beat']} sentence {r['n']} reached {1000*(r['called']-r['target']):.0f} ms after its first word")
shutil.rmtree(work)
