"""v1 captions: cue boundaries inside a beat are placed by character share. Compare each internal cue boundary with
where the speech actually pauses (the silence nearest to it, >= 120 ms, in the beat's wav)."""
import json, sys, subprocess
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from pacing_lib import silences
from edu.render.media import caption_cues
v1 = Path(sys.argv[1])
plan = json.loads((v1 / "plan.json").read_text())
errs = []
for sc in plan["scenes"]:
    for b in sc["beats"]:
        wav = v1 / "audio" / f"{b['id']}.wav"
        dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)]))
        cues = caption_cues(0.0, dur, b["narration"])
        gaps = [(st + d / 2) for st, d, end in silences(wav) if not end and st > 0.05]
        for (_, cut, _) in cues[:-1]:
            if gaps:
                errs.append(min(gaps, key=lambda g: abs(g - cut)) - cut)
errs = np.array(errs)
print(f"v1 internal cue boundaries: n={len(errs)}; |error| median {1000*np.median(abs(errs)):.0f} ms, p90 {1000*np.percentile(abs(errs),90):.0f} ms, max {1000*abs(errs).max():.0f} ms")
