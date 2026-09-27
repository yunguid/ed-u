"""STT bench: accuracy (WER, jargon recall) and warm latency per model, condition, and prompt.

usage: python bench_stt.py whisper <repo>...    (voice-tutor env)
       python bench_stt.py parakeet <repo>      (pk env)
Writes results/stt_<model>.json.
"""

import json
import sys
import time
from pathlib import Path

from text_metrics import jargon_hits, wer

HERE = Path(__file__).parent
SAMPLES = HERE / "samples"
CONDITIONS = ["clean", "noisy", "aac"]

# The prompt the tutor would build from the lesson being watched: title + learning goals (see tutor.stt_prompt).
DELAUNAY_PROMPT = (
    "Delaunay Triangulation: The Triangles Hidden in Voronoi. Voronoi diagram, circumcircle, circumcenter, "
    "perpendicular bisector, obtuse triangle, slivers, edge flip, empty circumcircle property."
)
PROMPTS = {
    "q1": DELAUNAY_PROMPT, "q2": DELAUNAY_PROMPT, "q3": DELAUNAY_PROMPT, "q5": DELAUNAY_PROMPT,
    "q6": DELAUNAY_PROMPT, "q9": DELAUNAY_PROMPT,
    "q4": "IRR vs MOIC: two ways to score an LBO. Internal rate of return, multiple on invested capital, hold period.",
    "q7": "Leverage in an LBO: debt, EBITDA multiples, entry and exit multiple, interest coverage.",
    "q8": "Filament temperatures on the Bambu Lab printer: PLA, PETG, nozzle and bed temperature, stringing.",
}


def whisper_backend(repo: str):
    import mlx_whisper

    def run(path: Path, prompt: str | None) -> str:
        r = mlx_whisper.transcribe(
            str(path), path_or_hf_repo=repo, language="en", initial_prompt=prompt,
            condition_on_previous_text=False, verbose=None,
        )
        return r["text"].strip()

    return run


def parakeet_backend(repo: str):
    from parakeet_mlx import from_pretrained

    model = from_pretrained(repo)

    def run(path: Path, prompt: str | None) -> str:
        assert prompt is None, "parakeet has no text prompt"
        return model.transcribe(str(path)).text.strip()

    return run


def main() -> None:
    kind, repos = sys.argv[1], sys.argv[2:]
    manifest = json.loads((SAMPLES / "manifest.json").read_text())
    for repo in repos:
        name = repo.split("/")[-1]
        t0 = time.monotonic()
        run = whisper_backend(repo) if kind == "whisper" else parakeet_backend(repo)
        first = SAMPLES / manifest[0]["clean"]
        run(first, None)
        cold_s = time.monotonic() - t0  # model load + first transcription of a 5-6 s clip
        prompt_modes = [False, True] if kind == "whisper" else [False]
        rows = []
        for cond in CONDITIONS:
            for use_prompt in prompt_modes:
                for m in manifest:
                    prompt = PROMPTS[m["qid"]] if use_prompt else None
                    t = time.monotonic()
                    hyp = run(SAMPLES / m[cond], prompt)
                    dt = time.monotonic() - t
                    errs, n = wer(m["text"], hyp)
                    hits, terms = jargon_hits(m["qid"], hyp)
                    rows.append({
                        "qid": m["qid"], "voice": m["voice"], "cond": cond, "prompt": use_prompt,
                        "seconds": m["seconds"], "latency_s": round(dt, 3), "errs": errs, "ref_words": n,
                        "hits": hits, "terms": terms, "hyp": hyp,
                    })
        # Edge cases: a press with no speech (room noise only) and a cough-length blip.
        edge = []
        for f in sorted(SAMPLES.glob("edge_*")):
            for use_prompt in prompt_modes:
                edge.append({"file": f.name, "prompt": use_prompt, "hyp": run(f, DELAUNAY_PROMPT if use_prompt else None)})
        out = {"model": name, "cold_s": round(cold_s, 2), "rows": rows, "edge": edge}
        (HERE / "results" / f"stt_{name}.json").write_text(json.dumps(out, indent=1))
        print(name, "cold", round(cold_s, 2), "s;", len(rows), "rows", flush=True)


if __name__ == "__main__":
    main()
