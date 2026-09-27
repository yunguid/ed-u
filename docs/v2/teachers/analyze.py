"""Measure how teachers talk vs ed-u narration. Reads corpus/manifest.json, writes metrics.json + prints tables."""
import re, json, statistics as st
from collections import defaultdict, Counter
from pathlib import Path
H = Path(__file__).parent; C = H/'corpus'
man = json.load(open(C/'manifest.json'))

ABBR = r'(?<!\bMr)(?<!\bMrs)(?<!\bDr)(?<!\bSt)(?<!\bvs)(?<!\be\.g)(?<!\bi\.e)(?<!\bU\.S)(?<!\bB\.F)(?<!\bNo)'
SPLIT = re.compile(ABBR + r'(?<=[.?!])["\')\]]?\s+(?=["\'(]?[A-Z0-9"])')
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\-]*")

def sentences(t):
    t = re.sub(r'\s*(—|--)\s*', ' — ', t)
    return [s.strip() for s in SPLIT.split(t) if WORD.search(s)]

def wc(s): return len(WORD.findall(s))

def pct(xs, p):
    xs = sorted(xs); k = (len(xs) - 1) * p; f = int(k); c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)

# markers counted per 1,000 words. (^) = sentence-initial only.
MARKERS = {
    'Now (^)': r'(?:^)now\b', 'So (^)': r'(?:^)so\b', 'Well (^)': r'(?:^)well\b', 'But (^)': r'(?:^)but\b',
    'And (^)': r'(?:^)and\b', 'Okay/All right (^)': r'(?:^)(?:okay|ok|all right|alright)\b',
    'you see': r"\byou see\b", "here's the thing": r"\bhere'?s the (?:thing|point|idea|question)\b",
    'the point is': r'\bthe (?:point|idea|trick|question|thing) (?:is|here is)\b',
    'in other words / that is': r'\bin other words\b|(?:^|, )that is,', 'notice': r'\bnotic(?:e|ed|ing)\b',
    'because': r'\bbecause\b', 'which means / so that': r'\bwhich means\b|\bmeaning that\b',
    'for example/instance': r'\bfor (?:example|instance)\b', 'suppose/imagine/picture': r'\b(?:suppose|imagine|picture)\b',
    "let's / let me": r"\blet'?s\b|\blet me\b|\blet us\b",
}
THINK = {
    'actually': r'\bactually\b', 'I mean': r'\bI mean\b', 'wait': r'\bwait\b', "let's see": r"\blet'?s see\b|\blet me see\b",
    'I think/guess/suppose': r'\bI (?:think|guess|suppose|believe)\b', 'or rather / no,': r'\bor rather\b|(?:^|[.,] )no, ',
    'in fact': r'\bin fact\b', 'of course': r'\bof course\b', 'hmm/huh': r'\b(?:hmm+|huh)\b',
    'false start (— restarts)': r' — ',
}
PRON = {'I/me/my': r"\b(?:I|me|my|mine|myself|I'm|I've|I'll|I'd)\b", 'we/us/our/let\'s': r"\b(?:we|us|our|ours|we're|we've|we'll|we'd|let's)\b",
        'you/your': r"\b(?:you|your|yours|yourself|you're|you've|you'll|you'd)\b"}
TAGQ = re.compile(r"(?:,|\b)\s*(?:right|okay|ok|yes|no|isn't it|aren't they|don't you|doesn't it|you know|see)\?\s*$", re.I)
NAMING = {  # describe-first naming: the name arrives after the thing
    'X is called / we call it / known as': r"\b(?:is|are|was|were) called\b|\bwe(?:'ll)? call\b|\blet'?s call\b|\bknown as\b|\bcall (?:this|that|it|them)\b|\bthe name (?:of|for)\b|\bwhat we call\b|\bso[- ]called\b",
}
STOP = set("""a an the and or but so of to in on at for with by from as is are was were be been being it its this that these those
there here i you we they he she him her them my your our their me us what which who whom whose when where why how not no yes do does did
have has had will would can could should may might must shall just very also then than if because about into out up down over under again
now well okay all right some any more most one two three first like get got going go let let's it's that's i'm you're we're don't
can't isn't doesn't there's what's thing things way really only even much many kind sort""".split())

def content(s): return {w.lower() for w in WORD.findall(s) if w.lower() not in STOP and len(w) > 3}

def measure(text):
    S = sentences(text); L = [wc(s) for s in S]; W = sum(L); k = 1000 / W
    low = [s.lower() for s in S]
    def rate(pat): return sum(len(re.findall(pat, s, flags=re.I)) for s in (low if '(?:^)' in pat else S)) * k
    q = [s for s in S if s.rstrip('"\' ').endswith('?')]
    diffs = [abs(a - b) for a, b in zip(L, L[1:])]
    long_short = sum(1 for a, b in zip(L, L[1:]) if a >= 20 and b <= 8) / max(1, sum(1 for a in L[:-1] if a >= 20))
    ac = st.correlation(L[:-1], L[1:]) if len(L) > 3 else 0
    # restatement: share of sentences whose content words overlap >=50% with one of the previous 5 sentences
    cs = [content(s) for s in S]; rest = 0
    for i, c in enumerate(cs):
        if len(c) >= 3 and any(len(c & p) / len(c) >= 0.5 for p in cs[max(0, i - 5):i]): rest += 1
    return dict(
        words=W, sentences=len(S), mean=st.mean(L), sd=st.pstdev(L), p10=pct(L, .1), p50=pct(L, .5), p90=pct(L, .9),
        over25=sum(l > 25 for l in L) / len(L), under8=sum(l < 8 for l in L) / len(L), over20=sum(l > 20 for l in L) / len(L),
        mean_abs_step=st.mean(diffs), lag1_autocorr=ac, long_then_short=long_short,
        q_per_1k=len(q) * k, q_share=len(q) / len(S), tag_q_per_1k=sum(bool(TAGQ.search(x)) for x in q) * k,
        restate_share=rest / len(S),
        markers={m: rate(p) for m, p in MARKERS.items()}, think={m: rate(p) for m, p in THINK.items()},
        pron={m: rate(p) for m, p in PRON.items()}, naming={m: rate(p) for m, p in NAMING.items()},
        lengths=L,
    )

res = {}
for m in man:
    t = (C/f"{m['slug']}.txt").read_text()
    r = measure(t); r.update(teacher=m['teacher'], sentence_ok=m['sentence_metrics_ok'], kind=m['kind']); res[m['slug']] = r
json.dump(res, open(H/'metrics.json', 'w'), indent=1)

# pool per teacher (lengths pooled; rates word-weighted)
groups = defaultdict(list)
for slug, r in res.items(): groups[r['teacher']].append(r)
ORDER = ['Feynman', '3Blue1Brown', 'Strang', 'Lewin', 'Kagan', 'Bloom', 'Sandel', 'ed-u current (overview plans)', 'ed-u v1 samples (concept)']
def pool(rs, sentence=True):
    rs2 = [r for r in rs if r['sentence_ok']] if sentence else rs
    L = [l for r in rs2 for l in r['lengths']]
    return L
out = {}
for g in ORDER:
    rs = groups[g]; W = sum(r['words'] for r in rs)
    wavg = lambda f: sum(f(r) * r['words'] for r in rs) / W
    rsS = [r for r in rs if r['sentence_ok']]; WS = sum(r['words'] for r in rsS)
    wavgS = lambda f: sum(f(r) * r['words'] for r in rsS) / WS
    L = pool(rs)
    diffs_all = []
    o = dict(texts=len(rs), words=W, sentences=len(L), mean=st.mean(L), sd=st.pstdev(L), p10=pct(L, .1), p50=pct(L, .5), p90=pct(L, .9),
             over25=sum(l > 25 for l in L) / len(L), over20=sum(l > 20 for l in L) / len(L), under8=sum(l < 8 for l in L) / len(L),
             mean_abs_step=wavgS(lambda r: r['mean_abs_step']), lag1=wavgS(lambda r: r['lag1_autocorr']),
             long_then_short=wavgS(lambda r: r['long_then_short']),
             q_per_1k=wavg(lambda r: r['q_per_1k']), q_share=wavgS(lambda r: r['q_share']), tag_q_per_1k=wavg(lambda r: r['tag_q_per_1k']),
             restate=wavgS(lambda r: r['restate_share']))
    for fam in ('markers', 'think', 'pron', 'naming'):
        o[fam] = {k: wavg(lambda r, k=k: r[fam][k]) for k in rs[0][fam]}
    out[g] = o
json.dump(out, open(H/'metrics_by_teacher.json', 'w'), indent=1)

short = {'Feynman': 'Feynman', '3Blue1Brown': '3B1B', 'Strang': 'Strang', 'Lewin': 'Lewin', 'Kagan': 'Kagan', 'Bloom': 'Bloom', 'Sandel': 'Sandel',
         'ed-u current (overview plans)': 'ed-u plans', 'ed-u v1 samples (concept)': 'ed-u v1'}
def row(cells): print('| ' + ' | '.join(str(c) for c in cells) + ' |')
hdr = ['metric'] + [short[g] for g in ORDER]
print('\n### Size'); row(hdr); row(['---'] * len(hdr))
row(['texts'] + [out[g]['texts'] for g in ORDER]); row(['words'] + [out[g]['words'] for g in ORDER]); row(['sentences (sentence stats)'] + [out[g]['sentences'] for g in ORDER])
print('\n### Sentence length (words)'); row(hdr); row(['---'] * len(hdr))
for k, f in [('mean', '{:.1f}'), ('sd', '{:.1f}'), ('p10', '{:.0f}'), ('p50', '{:.0f}'), ('p90', '{:.0f}'), ('under8', '{:.0%}'), ('over20', '{:.0%}'), ('over25', '{:.0%}'),
             ('mean_abs_step', '{:.1f}'), ('lag1', '{:.2f}'), ('long_then_short', '{:.0%}')]:
    row([k] + [f.format(out[g][k]) for g in ORDER])
print('\n### Questions and restatement'); row(hdr); row(['---'] * len(hdr))
for k, f in [('q_per_1k', '{:.1f}'), ('q_share', '{:.0%}'), ('tag_q_per_1k', '{:.1f}'), ('restate', '{:.0%}')]:
    row([k] + [f.format(out[g][k]) for g in ORDER])
for fam in ('markers', 'think', 'pron', 'naming'):
    print(f'\n### {fam} per 1,000 words'); row(hdr); row(['---'] * len(hdr))
    for k in out[ORDER[0]][fam]:
        row([k] + ['{:.1f}'.format(out[g][fam][k]) for g in ORDER])
