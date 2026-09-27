"""Analogy threading: for a hand-picked analogy vehicle per text, how many 150-word windows mention it and over what span."""
import re
from pathlib import Path
C = Path(__file__).parent/'corpus'
CASES = [  # (text, vehicle regex, what the vehicle maps onto)
 ('feynman_flp_ch4_energy', r'\bblocks?\b|\bDennis\b', 'Dennis blocks -> energy'),
 ('feynman_fun_to_imagine', r'\bpartners?\b|\bpeople\b|\bteam\b', 'atoms as people wanting partners'),
 ('feynman_messenger1_gravitation', r'\bangels?\b|\bwings\b', 'angels pushing planets'),
 ('3b1b_aircAruvnKk', r'\bbrain\b|\bbiolog', 'brain -> network'),
 ('kagan_yJVpJ588ASc', r'\bquartet\b|\bstring\b', 'string quartet -> dying alone'),
 ('sandel_ep1_bbc', r'\btrolley\b', 'trolley (thought experiment)'),
 ('edu_plan_a9e03f6fc162', r'\bvillag', 'village in a game -> our world'),
 ('edu_plan_f4f315feed9f', r'\bcity\b|\bvillages?\b|\brebuilt\b', 'galaxy as an old city'),
 ('edu_plan_c4581c91f087', r'\bcookbook\b|\brecipes?\b', 'DNA as cookbook'),
 ('edu_plan_bb5a22df9aad', r'\bbuilding site\b|\bbuilders?\b|\bsite\b|\bbattery\b', 'building site'),
 ('edu_plan_16db48f3f21a', r'\bcrews?\b|\bsnap\b|\brepair\b', 'repair crews'),
 ('edu_sample1', r'\bhouse\b|\bmortgage\b|\btenant\b', 'rental house -> LBO'),
 ('edu_sample3', r'\bglass(es)?\b', 'glasses -> brackets'),
 ('edu_sample4', r'\btape\b', 'packing tape -> warping'),
]
for slug, rx, label in CASES:
    w = (C/f'{slug}.txt').read_text().split(); n = len(w)
    hits = [i for i, x in enumerate(w) if re.search(rx, x, re.I)]
    wins = [(i, i + 150) for i in range(0, n, 150)]
    cov = sum(any(a <= h < b for h in hits) for a, b in wins)
    span = (hits[-1] - hits[0]) / n if hits else 0
    print(f'| {slug} | {label} | {len(hits)} | {len(hits)*1000/n:.1f} | {cov}/{len(wins)} ({cov/len(wins):.0%}) | {hits[0]/n:.0%}-{hits[-1]/n:.0%} |' if hits else f'| {slug} | none')
