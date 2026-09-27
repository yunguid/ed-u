"""Boundary-robust measures: clause chunk lengths (words between any punctuation) and caption splittability."""
import json, re
from collections import defaultdict
from pathlib import Path
H = Path(__file__).parent
src = (H/'analyze.py').read_text(); exec(src[:src.index('# markers')])  # sentences, wc, pct
man = json.load(open(H/'corpus/manifest.json'))
CUT = re.compile(r'[,;:]\s+|\s+—\s+|\s+(?=(?:and|but|because|which|so|where|while|when|until|since|though|although|if|or)\b)')
g = defaultdict(lambda: dict(ch=[], s=0, long=0, ok=0))
for m in man:
    if not m['sentence_metrics_ok']: continue
    for s in sentences((H/'corpus'/f"{m['slug']}.txt").read_text()):
        d = g[m['teacher']]; d['s'] += 1
        pieces = [p for p in re.split(r'[,;:]\s+|\s+—\s+', s) if WORD.search(p)]
        d['ch'] += [wc(p) for p in pieces]
        if len(s) > 100:  # over two caption lines: can it be cut into <=100-char cues at clause boundaries?
            d['long'] += 1
            parts = [p for p in CUT.split(s) if p.strip()]
            # greedy pack parts into cues of <= 100 chars
            cues, cur = [], ''
            for p in parts:
                if cur and len(cur) + 1 + len(p) > 100: cues.append(cur); cur = p
                else: cur = (cur + ' ' + p).strip()
            cues.append(cur)
            if all(len(c) <= 100 for c in cues): d['ok'] += 1
print('| group | clause chunk p50 | p90 | chunks >15 words | sentences >100 chars | of those, splittable at clause bounds into <=100-char cues |')
print('|---|---|---|---|---|---|')
for t, d in g.items():
    c = d['ch']
    print(f"| {t} | {pct(c,.5):.0f} | {pct(c,.9):.0f} | {sum(x>15 for x in c)/len(c):.0%} | {d['long']/d['s']:.0%} | {d['ok']/max(1,d['long']):.0%} |")
