"""Build corpus/*.txt (teacher speech only) + corpus/manifest.json from raw downloads and ed-u files."""
import re, json, html, os
from pathlib import Path
import pypdf  # already installed; used only to read the Feynman chapter PDF
H = Path(__file__).parent; S = H/'subs'; R = H/'raw'; C = H/'corpus'; C.mkdir(exist_ok=True)
REPO = Path('/Users/luke/Atlas/Projects/ed-u')
man = []

FILLER = re.compile(r"\b(?:uh|um|er|uh-huh)\b[,.]?\s*", re.I)
def norm(t):
    t = t.replace('\u2019', "'").replace('\u2018', "'").replace('\u201c', '"').replace('\u201d', '"').replace('\xa0', ' ')
    t = FILLER.sub('', t)
    t = re.sub(r'\((?:laughter|applause|laughs)\)|\[[^\]]*\]', ' ', t, flags=re.I)
    return re.sub(r'\s+', ' ', t).strip()

def drop_turns(t, teacher_label, other_labels):
    """Keep only the teacher's turns in a labelled transcript."""
    pat = '(' + '|'.join(re.escape(l) for l in [teacher_label] + other_labels) + ')'
    parts = re.split(pat, t)
    out, keep = [], True
    for p in parts:
        if p == teacher_label: keep = True; continue
        if p in other_labels: keep = False; continue
        if keep: out.append(p)
    return ' '.join(out)

def add(slug, teacher, title, source, text, note='', sentence_ok=True, kind='spoken'):
    text = norm(text)
    (C/f'{slug}.txt').write_text(text + '\n')
    man.append(dict(slug=slug, teacher=teacher, title=title, source=source, words=len(text.split()),
                    kind=kind, sentence_metrics_ok=sentence_ok, note=note))

rd = lambda p: p.read_text(encoding='utf-8', errors='ignore')
yt = lambda i: f'https://www.youtube.com/watch?v={i}'

# --- Feynman ---
t = rd(R/'fun.html'); t = re.sub(r'<script.*?</script>|<style.*?</style>', '', t, flags=re.S)
t = html.unescape(re.sub(r'<[^>]+>', ' ', t)); t = re.sub(r'\(\*+\)|\*\*', '', t)
i = t.find("It's Interesting that"); t = t[i:]  # skip the transcriber's header
add('feynman_fun_to_imagine', 'Feynman', 'Fun to Imagine (BBC 1983), full', 'http://antoine.wojdyla.fr/assets/traductions/feynman_fun_en.html', t,
    note='volunteer transcript by A. Wojdyla; interviewer prompts are not in it')
t = rd(S/'msg_6wuXkKi6sK8.en.txt'); t = t[t.find("It's odd, but in the infrequent") if "It's odd" in t else t.find('It’s odd'):]
add('feynman_messenger1_gravitation', 'Feynman', 'Messenger Lecture 1: The Law of Gravitation (Cornell 1964)', yt('6wuXkKi6sK8'), t,
    note='human captions matching the Caltech script; introducer removed')
t = rd(S/'msg_XeD8zT596mk.en.txt'); t = t[t.find('Hi. I can see'):]
add('feynman_messenger2_math', 'Feynman', 'Messenger Lecture 2: The Relation of Mathematics to Physics', yt('XeD8zT596mk'), t, note='human captions')
# FLP ch.4 (written; caltech site is Cloudflare-blocked to scripts, so the Rutgers course copy of the chapter PDF is used)
words = set(w.strip().lower() for w in open('/usr/share/dict/words'))
raw = '\n'.join(p.extract_text() for p in pypdf.PdfReader(R/'fey_ch4.pdf').pages)
raw = '\n'.join(l for l in raw.split('\n') if not re.match(r'^\s*4-\d', l))  # drop section headings, TOC, page numbers  # skip the chapter's table of contents
lines = [l for l in raw.split('\n') if len(re.findall(r'[A-Za-z]{3,}', l)) >= 5]  # drop equation/figure lines
t = ' '.join(lines); t = re.sub(r'(\w)-\s+(\w)', r'\1\2', t)
toks = t.split(); out = []
for tok in toks:  # repair pdf spacing like "differen t", "natur e"
    if out:
        a = re.sub(r'\W', '', out[-1]).lower(); b = re.sub(r'\W', '', tok).lower()
        if a and b and (a + b) in words and (a not in words or b not in words or (len(b) == 1 and b not in 'ai') or (len(a) == 1 and a not in 'ai')) and not re.search(r'[.,;:?!]$', out[-1]):
            out[-1] = out[-1] + tok; continue
    out.append(tok)
t = ' '.join(out); t = t[t.find('In this chapter'):]
add('feynman_flp_ch4_energy', 'Feynman', 'Feynman Lectures on Physics I, ch.4 Conservation of Energy, full chapter prose (written)',
    'https://www.physics.rutgers.edu/~kotliar/278/feynman_energy.pdf (copy of https://www.feynmanlectures.caltech.edu/I_04.html)', t,
    kind='written', note='edited book prose, not live speech; equation lines dropped; PDF spacing repaired with a dictionary')

# --- 3Blue1Brown ---
for i, title in [('WUvTyaaNkzM', 'Essence of calculus, ch.1'), ('9vKqVkMQHKk', 'The paradox of the derivative, ch.2'),
                 ('aircAruvnKk', 'But what is a neural network? ch.1')]:
    add(f'3b1b_{i}', '3Blue1Brown', title, yt(i), rd(S/f'{i}.en.txt'), note='creator-uploaded captions')

# --- MIT OCW ---
for i, title in [('J7DzL2_Na80', '18.06 Lecture 1: The Geometry of Linear Equations'), ('QVKj3LADCnA', '18.06 Lecture 2: Elimination with Matrices')]:
    add(f'strang_{i}', 'Strang', title, yt(i), rd(S/f'{i}.en.txt'),
        note='only machine captions (with punctuation) exist on this upload; fillers stripped; sentence bounds are the ASR\'s guesses')
for i, title in [('GtOGurrUPmQ', '8.01 Lecture 1: Powers of 10, Units, Dimensions, Scaling'), ('q9IWoQ199_o', '8.01 Lecture 2: 1D Kinematics')]:
    t = drop_turns(rd(S/f'{i}.en.txt'), 'LEWIN:', ['ZACH:', 'STUDENT:', 'CLASS:', 'AUDIENCE:'])
    add(f'lewin_{i}', 'Lewin', title, yt(i), t, note='OCW human captions; student turns removed')

# --- Yale ---
for i, t_, lab in [('p2J7wSuFRl8', 'PHIL 176 Death, Lecture 1: Course introduction', 'Professor Shelly Kagan:'),
                   ('yJVpJ588ASc', 'PHIL 176 Death, Lecture 16: Dying alone; the badness of death I', 'Professor Shelly Kagan:'),
                   ('P3FKHH2RzjI', 'PSYC 110, Lecture 1: Introduction', 'Professor Paul Bloom:'),
                   ('7emS3ye3cVU', 'PSYC 110, Lecture 3: Foundations: Freud', 'Professor Paul Bloom:')]:
    t = drop_turns(rd(S/f'{i}.en.txt'), lab, ['Student:', 'Students:'])
    who = 'Kagan' if 'Kagan' in lab else 'Bloom'
    add(f'{who.lower()}_{i}', who, t_, yt(i), t, note='Yale Open Courses human transcript (captions); student turns removed')

# --- Harvard ---
t = rd(R/'sandel_sub.html'); t = re.sub(r'<script.*?</script>|<style.*?</style>', '', t, flags=re.S)
t = html.unescape(re.sub(r'<[^>]+>', ' ', t)); t = re.sub(r'\d+:\d\d:\d\d', ' ', t)
t = t[t.find('This is a course about justice'):]; t = re.sub(r'\b[A-Z]{4,}\b', ' ', t)
end = t.find('Subtitles'); t = t[:end] if end > 0 else t
add('sandel_ep1_bbc', 'Sandel', 'Justice Ep.1: The Moral Side of Murder (BBC broadcast subtitles)', 'https://subsaga.com/bbc/crime/justice/1-the-moral-side-of-murder.html', t,
    note='BBC subtitles (human); student answers cannot be separated and are included')
t = rd(S/'0O2Rq4HJBxw.en.txt'); t = t[t.find('last time we argued'):]
add('sandel_ep2_yt', 'Sandel', 'Justice Ep.2: Putting a Price Tag on Life', yt('0O2Rq4HJBxw'), t, sentence_ok=False,
    note='YouTube captions with run-on punctuation: lexical rates only, excluded from sentence-length stats; students included')

# --- ed-u ---
for d in sorted(x for x in (REPO/'data/lessons').iterdir() if (x/'plan.json').exists()):
    p = json.loads((d/'plan.json').read_text())
    # one sentence per caption: join with explicit sentence ends preserved
    sents = [s.strip() for sc in p['scenes'] for b in sc['beats'] for s in b['sentences']]
    add(f'edu_plan_{d.name}', 'ed-u current (overview plans)', p['title'], f'data/lessons/{d.name}/plan.json', ' '.join(sents), kind='edu')
md = (REPO/'docs/v2/script-quality/samples.md').read_text()
for k, chunk in enumerate(re.split(r'^## \d+\. ', md, flags=re.M)[1:], 1):
    title = chunk.split('\n', 1)[0]
    body = [l for l in chunk.split('\n')[1:] if l.strip() and not l.startswith(('#', '>', '*')) ]
    add(f'edu_sample{k}', 'ed-u v1 samples (concept)', title, 'docs/v2/script-quality/samples.md', ' '.join(body), kind='edu')

json.dump(man, open(C/'manifest.json', 'w'), indent=1)
for m in man: print(f"{m['words']:6d}  {m['teacher']:28s} {m['slug']}")
