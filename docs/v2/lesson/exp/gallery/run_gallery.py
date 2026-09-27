import asyncio, json, sys
from pathlib import Path
from edu.render import runner, media, static_check
d = Path(sys.argv[1]).resolve()
code = (d / "scene.py").read_text()
print("static:", static_check.check(code, "Gallery", [f"g{i}" for i in range(1, 9)]))
p = asyncio.run(runner.run_probe(d, "Gallery"))
print("probe ok:", p.ok, p.error, json.dumps(p.issues, indent=0)[:1500])
r = asyncio.run(runner.render(d, "Gallery", quality="l"))
print("render:", r.duration, r.timings["beats"][:2])
shots = [(b["id"], b["end"] - 2 / 15) for b in r.timings["beats"]]
print(media.extract_frames(r.mp4, shots, d / "frames"))
