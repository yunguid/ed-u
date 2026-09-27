"""Print a seeded sample of questions with the 3 sentences that follow, for hand classification."""
import json, random, re
from pathlib import Path
H = Path(__file__).parent
src = (H/'analyze.py').read_text(); exec(src[:src.index('def pct')])  # WORD, SPLIT, sentences, wc
man = json.load(open(H/'corpus/manifest.json'))
by = {}
for m in man:
    if not m['sentence_metrics_ok']: continue
    S = sentences((H/'corpus'/f"{m['slug']}.txt").read_text())
    for i, s in enumerate(S):
        if s.rstrip('"\' ').endswith('?'):
            by.setdefault(m['teacher'], []).append((m['slug'], i, s, ' / '.join(S[i+1:i+4])))
random.seed(7)
for t, qs in by.items():
    n = 12
    pick = random.sample(qs, min(n, len(qs)))
    print(f'\n##### {t} ({len(qs)} questions total)')
    for k, (slug, i, q, nxt) in enumerate(pick, 1):
        print(f'[{t[:3]}{k}] {slug}#{i}: Q: {q[-220:]}\n      -> {nxt[:330]}')
