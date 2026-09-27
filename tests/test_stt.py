"""edu.stt on the voice track's preserved recordings (docs/v2/voice/samples): the speech gate, and a regression of
small.en with a lesson vocabulary prompt on the 36 noisy browser-shaped clips (4 voices, +10 dB pink noise,
webm/opus). Runs the real model (loaded once, about 2 s) on the GPU.

The WER and jargon metrics are the voice track's `text_metrics.py`, copied unchanged, so the numbers compare with
docs/v2/voice/results/stt_whisper-small.en-mlx.json (noisy, prompt: WER 1.42%, jargon 91/96 = 94.8%).
"""

import asyncio
import json
import re
from pathlib import Path

import numpy as np

from edu import stt

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "docs" / "v2" / "voice" / "samples"
FIXTURES = REPO / "tests" / "fixtures" / "stt"
MANIFEST = json.loads((SAMPLES / "manifest.json").read_text())
DELAUNAY_PLAN = json.loads((REPO / "docs" / "v2" / "fixtures" / "delaunay1" / "plan.json").read_text())

# The prompts the voice track measured with (docs/v2/voice/bench_stt.py): "<lesson title>. <key terms>."
DELAUNAY = ("Delaunay Triangulation: The Triangles Hidden in Voronoi. Voronoi diagram, circumcircle, circumcenter, "
            "perpendicular bisector, obtuse triangle, slivers, edge flip, empty circumcircle property.")
BENCH_PROMPTS = {
    "q1": DELAUNAY, "q2": DELAUNAY, "q3": DELAUNAY, "q5": DELAUNAY, "q6": DELAUNAY, "q9": DELAUNAY,
    "q4": "IRR vs MOIC: two ways to score an LBO. Internal rate of return, multiple on invested capital, hold period.",
    "q7": "Leverage in an LBO: debt, EBITDA multiples, entry and exit multiple, interest coverage.",
    "q8": "Filament temperatures on the Bambu Lab printer: PLA, PETG, nozzle and bed temperature, stringing.",
}

# ---- text_metrics.py (voice track) ----
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
FILLERS = {"um", "uh", "hmm", "mm", "er"}
JARGON = {  # key terms each question must come through with; matched on the transcript squashed to [a-z0-9]
    "q1": ["perpendicularbisector"],
    "q2": ["outsidethetriangle", "insidethetriangle"],
    "q3": ["143|hundredandfortythree|hundredfortythree", "opposite", "sharededge"],
    "q4": ["irr", "moic"],
    "q5": ["delaunay", "voronoi", "dual"],
    "q6": ["circumcenter", "obtuse"],
    "q7": ["leverage", "ebitda", "lbo"],
    "q8": ["petg", "pla", "bambu", "nozzle"],
    "q9": ["bluecorner", "greentriangle", "circle", "seed"],
}


def _num(n: int) -> list[str]:
    if n < 20:
        return [ONES[n]]
    if n < 100:
        return [TENS[n // 10]] + ([ONES[n % 10]] if n % 10 else [])
    if n < 1000:
        return [ONES[n // 100], "hundred"] + (_num(n % 100) if n % 100 else [])
    if n < 10000:
        return _num(n // 1000) + ["thousand"] + (_num(n % 1000) if n % 1000 else [])
    return [str(n)]


def words(text: str) -> list[str]:
    text = text.lower().replace("-", " ").replace("’", "'")
    text = re.sub(r"(?<=\b[a-z])\.(?=[a-z]\b)", "", text)  # I.R.R. -> irr
    text = re.sub(r"[^a-z0-9' ]+", " ", text).replace("'", "")
    out: list[str] = []
    for tok in text.split():
        out += _num(int(tok)) if tok.isdigit() else [tok]
    out = [w for w in out if w not in FILLERS]
    norm: list[str] = []  # "one hundred and forty three" == "hundred forty three"
    for i, w in enumerate(out):
        if w == "and" and norm and norm[-1] == "hundred":
            continue
        if w == "one" and i + 1 < len(out) and out[i + 1] in ("hundred", "thousand"):
            continue
        norm.append(w)
    return norm


def wer(ref: str, hyp: str) -> tuple[int, int]:
    """(edit distance in words, reference length)."""
    r, h = words(ref), words(hyp)
    prev = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        cur = [i] + [0] * len(h)
        for j, hw in enumerate(h, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rw != hw))
        prev = cur
    return prev[-1], len(r)


def jargon_hits(qid: str, hyp: str) -> tuple[int, int]:
    s = re.sub(r"[^a-z0-9]", "", hyp.lower())
    terms = JARGON[qid]
    return sum(any(alt in s for alt in t.split("|")) for t in terms), len(terms)


# ---- tests ----


def _score(prompts: dict[str, str]) -> tuple[float, float, list[str]]:
    errs = ref_words = hits = terms = 0
    misses = []
    for m in MANIFEST:
        if m["qid"] not in prompts:
            continue
        hyp = stt._transcribe(stt.decode(SAMPLES / m["noisy"]), prompts[m["qid"]])
        e, n = wer(m["text"], hyp)
        h, t = jargon_hits(m["qid"], hyp)
        errs, ref_words, hits, terms = errs + e, ref_words + n, hits + h, terms + t
        if e or h < t:
            misses.append(f"{m['qid']} {m['voice']}: {hyp}")
    return errs / ref_words, hits / terms, misses


def test_small_en_with_a_lesson_prompt_holds_the_measured_accuracy_on_noisy_clips():
    wer_rate, jargon, misses = _score(BENCH_PROMPTS)
    print(f"36 noisy clips: WER {wer_rate:.4f}, jargon recall {jargon:.4f}", *misses, sep="\n  ")
    assert wer_rate <= 0.02 and jargon >= 0.90


def test_the_prompt_built_from_a_lesson_plan_holds_the_accuracy_on_that_lessons_questions():
    prompt = stt.lesson_prompt(DELAUNAY_PLAN)
    assert prompt == ("Delaunay triangulation: the triangles hidden in Voronoi. Seed points, Voronoi edges, Delaunay "
                      "edges, circumcircles and circumcenters, slivers and violations, scaffolding.")
    wer_rate, jargon, misses = _score({q: prompt for q in ("q1", "q2", "q3", "q5", "q6", "q9")})
    print(f"24 Delaunay clips, plan prompt: WER {wer_rate:.4f}, jargon recall {jargon:.4f}", *misses, sep="\n  ")
    assert wer_rate <= 0.02 and jargon >= 0.90


def test_a_title_case_lesson_title_does_not_title_case_the_question():
    """The E2E lesson's title, and its spoken question (macOS `say`, re-encoded as 32 kb/s opus like the browser's
    recorder). With the title as written in the prompt Whisper wrote "Why Does the Corner Lift First? Instead of the
    middle of the part."; names the narration capitalizes keep their capitals."""
    plan = {"title": "Why Did the Corner Lift? First Layer and Bed Adhesion",
            "color_roles": [{"symbol": s, "color": "RED", "meaning": ""} for s in (
                "the printed plastic (the phone stand and its lines)", "the build plate", "grip", "shrink pull",
                "skin oil", "bed heat")],
            "scenes": [{"beats": [{"sentences": ["Your Bambu probes with the nozzle itself.",
                                                 "Corner lift starts at the ends."]}]}]}
    assert stt.lesson_prompt(plan) == (
        "Why did the corner lift? First layer and bed adhesion. The printed plastic (the phone stand and its lines), "
        "the build plate, grip, shrink pull, skin oil, bed heat.")
    plan["title"] = "Leveling Your Bambu Printer"
    assert stt.lesson_prompt(plan).startswith("Leveling your Bambu printer. ")
    text = stt._transcribe(stt.decode(FIXTURES / "corner_lift_question.webm"), stt.lesson_prompt(plan | {
        "title": "Why Did the Corner Lift? First Layer and Bed Adhesion"}))
    assert text == "Why does the corner lift first, instead of the middle of the part?"


def test_the_gate_passes_every_speech_clip_and_no_press_without_speech():
    speech = [m[cond] for m in MANIFEST for cond in ("clean", "noisy", "aac")]
    silent = sorted(p.name for p in SAMPLES.glob("edge_*"))
    rejected_speech = [f for f in speech if not stt.speech_gate(stt.decode(SAMPLES / f)).speech]
    accepted_silence = [f for f in silent if stt.speech_gate(stt.decode(SAMPLES / f)).speech]
    assert (len(speech), len(silent)) == (108, 4)
    assert rejected_speech == [] and accepted_silence == []


def test_a_hands_free_press_that_hears_only_a_fan_until_the_45_s_cap_is_not_speech():
    # The fan clip's rare loud frames add up over 45 s to more voiced time than a short question has, so only the
    # energy-spread check (a fan does not modulate like syllables) keeps it from Whisper.
    fan = stt.decode(SAMPLES / "edge_fan_noise.webm")
    gate = stt.speech_gate(np.tile(fan, 15))
    assert gate.audio_s == 45.0 and gate.voiced_s >= stt.MIN_VOICED_S
    assert gate.speech is False


def test_a_knock_in_a_room_louder_than_the_fixed_floor_is_not_speech():
    # The fan runs at -40 to -36 dBFS, above the fixed -45 dBFS floor, and the knock spreads the frame energies past
    # 6 dB. Only the floor that rises with the room's own noise (p10 + 6 dB) leaves the knock too short to be speech.
    fan = stt.decode(SAMPLES / "edge_fan_noise.webm")
    knock = stt.decode(SAMPLES / "edge_blip.webm")
    x = fan.copy()
    x[stt.SR : stt.SR + len(knock)] += knock
    gate = stt.speech_gate(x)
    assert gate.speech is False and gate.voiced_s < stt.MIN_VOICED_S


def test_a_recording_without_speech_is_never_transcribed_and_no_audio_is_left_behind(monkeypatch, tmp_path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))

    def never(*_):
        raise AssertionError("a press without speech reached Whisper")

    monkeypatch.setattr(stt, "_transcribe", never)
    noise = (SAMPLES / "edge_fan_noise.webm").read_bytes()
    result = asyncio.run(stt.transcribe_recording(noise, "Delaunay Triangulation."))
    assert (result.text, result.speech, result.stt_s) == ("", False, 0.0) and result.audio_s > 1
    assert list(tmp_path.iterdir()) == []
