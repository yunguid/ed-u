"""Pacing analysis of a narrated lesson: token vs spoken-word rates, and the silences actually in the beat wavs."""
import json, re, sys, wave
from pathlib import Path
import numpy as np

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()

def num_words(n: int) -> int:
    """How many words English uses to say the integer n (n < 10**12)."""
    if n < 20: return 1
    if n < 100: return 1 + (n % 10 > 0)
    if n < 1000: return 2 + (num_words(n % 100) if n % 100 else 0)
    for size in (10**9, 10**6, 10**3):
        if n >= size: return num_words(n // size) + 1 + (num_words(n % size) if n % size else 0)

def spoken(text: str) -> int:
    count = 0
    for tok in text.split():
        m = re.search(r"\d[\d,]*(\.\d+)?", tok)
        if not m:
            count += 1; continue
        whole, _, frac = m[0].replace(",", "").partition(".")
        if re.fullmatch(r"(1[89]|20)\d\d", whole) and not frac and "$" not in tok:   # a year: "nineteen eighty"
            count += 2
        else:
            count += num_words(int(whole)) + (1 + len(frac) if frac else 0)
        count += ("$" in tok) + ("%" in tok) + (2 if "°C" in tok or "°F" in tok else 0)
        rest = re.sub(r"[\d,.$%°CF]", "", tok).strip("-.,?!")
        count += bool(rest) and not tok.endswith(("x", "s"))    # "3x" -> "three times" counted below
        count += tok.rstrip(".,?!").endswith("x")
    return count

def silences(path, thr_db=-45, win=0.01, min_s=0.12):
    w = wave.open(str(path)); sr = w.getframerate(); a = np.frombuffer(w.readframes(w.getnframes()), np.int16) / 32768
    h = int(sr * win); k = len(a) // h
    loud = 20 * np.log10(np.sqrt((a[:k*h].reshape(k, h) ** 2).mean(1)) + 1e-9) > thr_db
    out, i = [], 0
    while i < k:
        if not loud[i]:
            j = i
            while j < k and not loud[j]: j += 1
            if (j - i) * win >= min_s: out.append((i * win, (j - i) * win, j == k))
            i = j
        else: i += 1
    return out

if __name__ != "__main__":
    raise ImportError  # analysis only; import spoken() from edu.narration
d = Path(sys.argv[1])
nar = json.loads((d / "audio/narration.json").read_text())
plan = json.loads((d / "plan.json").read_text())
sents = [s for sc in plan["scenes"] for b in sc["beats"] for s in b["sentences"]]
tok = sum(len(s.split()) for s in sents); spk = sum(spoken(s) for s in sents)
speech = sum(c["end"] - c["start"] for b in nar["beats"].values() for c in b["sentences"])
total = nar["stats"]["narration_s"]
print(f"{d.name}: tokens {tok}, spoken words {spk} (+{100*(spk/tok-1):.1f}%)")
print(f"  speech time {speech:.1f} s, narration {total:.1f} s, pauses {total-speech:.1f} s ({100*(total-speech)/total:.0f}%)")
print(f"  token wpm: speech {60*tok/speech:.0f}, narration {60*tok/total:.0f} | spoken wpm: speech {60*spk/speech:.0f}, narration {60*spk/total:.0f}")
inner, ends, inside = [], [], []
for bid, b in nar["beats"].items():
    for st, dur, at_end in silences(d / "audio" / f"{bid}.wav"):
        (ends if at_end else inner).append(dur)
    # silences inside sentences (commas etc) = those not at a sentence boundary
print(f"  silences >=120 ms in beat wavs: between/within sentences n={len(inner)} median {1000*np.median(inner):.0f} ms "
      f"p10 {1000*np.percentile(inner,10):.0f} p90 {1000*np.percentile(inner,90):.0f}; beat tails median {1000*np.median(ends):.0f} ms")
sw = [len(s.split()) for s in sents]; sd = [c["end"]-c["start"] for b in nar["beats"].values() for c in b["sentences"]]
print(f"  sentence length: median {np.median(sd):.2f} s, p90 {np.percentile(sd,90):.2f} s, max {max(sd):.2f} s")
