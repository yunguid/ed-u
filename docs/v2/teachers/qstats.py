"""Automatic question-shape stats per group: opener stems and 'Q? Short answer.' pattern."""
import json, re
from collections import Counter, defaultdict
from pathlib import Path
H = Path(__file__).parent
src = (H/'analyze.py').read_text(); exec(src[:src.index('def pct')])
man = json.load(open(H/'corpus/manifest.json'))
g = defaultdict(lambda: Counter())
for m in man:
    if not m['sentence_metrics_ok']: continue
    S = sentences((H/'corpus'/f"{m['slug']}.txt").read_text())
    for i, s in enumerate(S):
        if not s.rstrip('"\' ').endswith('?'): continue
        c = g[m['teacher']]; c['n'] += 1
        low = s.lower()
        if low.startswith('so'): c['starts So'] += 1
        if low.startswith(('surely', 'but surely')) or ' surely ' in low: c['Surely'] += 1
        if re.match(r'(so, )?(could|would|can|is|are|does|do|did)\b', low): c['yes/no'] += 1
        if i + 1 < len(S) and wc(S[i+1]) <= 4 and not S[i+1].rstrip().endswith('?'): c['next ≤4 words'] += 1
        if i + 1 < len(S) and S[i+1].rstrip().endswith('?'): c['next is also ?'] += 1
for t, c in g.items():
    n = c['n']; print(f"{t:30s} n={n:4d} " + '  '.join(f"{k}={c[k]/n:.0%}" for k in ['starts So', 'Surely', 'yes/no', 'next ≤4 words', 'next is also ?']))
