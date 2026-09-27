"""Measure a rendered v2 scene: caption cue precision against the speech in the delivered audio, the pauses as heard,
and pacing over the video's length.

Caption precision: the scene is padded exactly as the assembler does (media.pad_audio_to_video), its audio decoded,
and each sentence's speech onset found at 1 ms resolution (first 5 ms window above -45 dBFS after the cue's
expected start minus 150 ms). A cue starts where its trimmed clip starts, EDGE_MARGIN_S (30 ms) before the speech
crosses -45 dB, so the expected onset lag is +30 ms; the spread around it is the precision.
"""
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

from edu import narration
from edu.render import media
from edu.schemas import LessonPlan

lesson_dir, sid = Path(sys.argv[1]), sys.argv[2]
sdir = lesson_dir / "scenes" / sid
plan = LessonPlan.model_validate_json((lesson_dir / "plan.json").read_text())
scene = next(s for s in plan.scenes if s.id == sid)
timings = {b["id"]: b for b in json.loads((sdir / "timings.json").read_text())["beats"]}
spoken = {b["id"]: b["sentences"] for b in json.loads((sdir / "beats.json").read_text())["beats"]}
cues = []
for b in scene.beats:
    cues += media.sentence_cues(timings[b.id]["start"], timings[b.id]["end"], spoken[b.id], b.sentences)

with tempfile.TemporaryDirectory() as tmp:
    padded, pcm = Path(tmp) / "padded.mp4", Path(tmp) / "a.wav"
    media.pad_audio_to_video(sdir / "render.mp4", padded)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(padded), "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le",
                    str(pcm)], check=True)
    video_s = media.duration(padded)
    with wave.open(str(pcm)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float64) / 32768

win = 240  # 5 ms at 48 kHz, evaluated every 1 ms
hop = 48
n = (len(a) - win) // hop
db = np.array([20 * np.log10(np.sqrt((a[i * hop: i * hop + win] ** 2).mean()) + 1e-9) for i in range(n)])
loud = db > -45


def onset_after(t):
    i = max(int(t * 1000), 0)
    while i < len(loud) and not loud[i]:
        i += 1
    return i / 1000


lags = []
for start, end, text in cues:
    lags.append(onset_after(start - 0.15) - start)
lags = np.array(lags)
print(f"{lesson_dir.name}/{sid}: {len(cues)} sentence cues over {video_s:.2f} s of video")
print(f"  speech onset minus cue start: mean {1000 * lags.mean():.1f} ms, min {1000 * lags.min():.1f}, max "
      f"{1000 * lags.max():.1f}, spread {1000 * (lags.max() - lags.min()):.1f} ms (expected +30 ms from the trim margin)")

# pauses as heard: silence (below -45 dB, 1 ms steps) between consecutive sentences' speech
gaps_in, gaps_beat = [], []
k = 0
for b in scene.beats:
    for j in range(len(b.sentences)):
        start, end, _ = cues[k]
        # end of speech before the next cue: last loud ms before the next cue's onset
        nxt = cues[k + 1][0] if k + 1 < len(cues) else video_s
        on_next = onset_after(nxt - 0.15) if k + 1 < len(cues) else None
        i = int((nxt if on_next is None else on_next) * 1000) - 1
        while i > 0 and not loud[i]:
            i -= 1
        if on_next is not None:
            (gaps_in if j + 1 < len(b.sentences) else gaps_beat).append(on_next - (i + 1) / 1000)
        k += 1
print(f"  heard pause between sentences in a beat: median {1000 * np.median(gaps_in):.0f} ms "
      f"(min {1000 * min(gaps_in):.0f}, max {1000 * max(gaps_in):.0f}, n={len(gaps_in)})")
print(f"  heard pause at beat boundaries (includes animation holds): median {1000 * np.median(gaps_beat):.0f} ms "
      f"(min {1000 * min(gaps_beat):.0f}, max {1000 * max(gaps_beat):.0f}, n={len(gaps_beat)})")
words = sum(narration.words(s) for b in scene.beats for s in b.sentences)
audio = sum(json.loads((sdir / "beats.json").read_text())["beats"][i]["duration"] for i in range(len(scene.beats)))
print(f"  {words} spoken words: {60 * words / audio:.0f} wpm over the narration ({audio:.1f} s), "
      f"{60 * words / video_s:.0f} wpm over the video ({video_s:.1f} s; holds add {video_s - audio:.1f} s)")
