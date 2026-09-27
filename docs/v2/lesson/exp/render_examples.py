"""Render scene.md's two examples with silent audio at the stated timings; frames at every beat end."""
import asyncio, json, re, subprocess, sys
from pathlib import Path
from edu.render import runner, media, static_check
L = Path(__file__).resolve().parents[1]
md = (L / "src/edu/prompts/scene.md").read_text()
blocks = re.findall(r"```text\n(.*?)```\n\n```python\n(.*?)```", md, re.S)
for text, code in blocks:
    cls = re.search(r"Class name: (\w+)", text)[1]
    d = L / "exp/examples" / cls
    (d / "audio").mkdir(parents=True, exist_ok=True)
    beats = []
    for m in re.finditer(r"^(s\d+b\d+) \(d = ([\d.]+) s.*?\n((?:  sentence.*\n)+)", text, re.M):
        bid, dur = m[1], float(m[2])
        sents = [{"start": float(a), "end": float(b)} for a, b in re.findall(r"\[([\d.]+) to ([\d.]+) s\]", m[3])]
        wav = d / "audio" / f"{bid}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", str(dur),
                        "-c:a", "pcm_s16le", str(wav)], check=True)
        beats.append({"id": bid, "audio": f"audio/{bid}.wav", "duration": dur, "sentences": sents})
    (d / "beats.json").write_text(json.dumps({"fps": 30, "beats": beats}))
    (d / "scene.py").write_text(code)
    ids = [b["id"] for b in beats]
    print(cls, "static:", static_check.check(code, cls, ids))
    p = asyncio.run(runner.run_probe(d, cls))
    print(cls, "probe:", p.ok, p.error, [(i["severity"], i["kind"], i["detail"][:120]) for i in p.issues], [b for b in p.beats if b["overrun"]])
    r = asyncio.run(runner.render(d, cls, quality="m"))
    print(cls, "render:", round(r.duration, 3), r.timings["beats"])
    media.extract_frames(r.mp4, [(b["id"], b["end"] - 2 / 30) for b in r.timings["beats"]], d / "frames")
