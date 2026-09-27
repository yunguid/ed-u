"""End-to-end voice tutor run on the real delaunay1 lesson: audio file -> transcript -> context -> answer.

usage: EDU_DATA=<dir> python e2e.py <effort> [frames: 2|1|0] [qids...]
Runs the questions in order as one lesson session (each sees the earlier Q&A) and writes
results/e2e_<effort>_f<frames>.json with per-stage latency.
"""

import asyncio
import json
import sys
import time
from pathlib import Path

import tutor

HERE = Path(__file__).parent
LESSON = Path(
    "/private/tmp/claude-501/-Users-luke-Atlas-Projects-ed-u/a75e8904-63bc-4245-9a14-7ac0ff0fd8b8/scratchpad/build/ai/data/lessons/delaunay1"
)
# (question id, recording, paused at t seconds, checkpoints answered by then)
QUESTIONS = [
    ("q1", "q1_Daniel_noisy.webm", 124.0, {"c1"}),
    ("q2", "q2_Rishi_noisy.webm", 199.0, {"c1", "c2"}),
    ("q3", "q3_Karen_noisy.webm", 262.0, {"c1", "c2", "c3"}),
]


def last_llm_record() -> dict:
    lines = tutor.llm.config.LLM_LOG.read_text().splitlines()
    return json.loads(lines[-1])


async def main() -> None:
    effort = sys.argv[1]
    n_frames = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    only = set(sys.argv[3:])
    lesson = tutor.Lesson.load(LESSON)
    prompt = tutor.stt_prompt(lesson.plan)

    # Warm the STT model once, as the server would when the theater opens.
    t = time.monotonic()
    tutor.transcribe(tutor.decode(HERE / "samples" / "q4_Samantha_clean.wav"), None)
    warmup_s = round(time.monotonic() - t, 2)

    history: list[tutor.QA] = []
    rows = []
    for qid, rec, t_pause, answered in QUESTIONS:
        if only and qid not in only:
            continue
        audio = HERE / "samples" / rec
        x, decode_s = tutor.timed(tutor.decode, audio)
        gate, gate_s = tutor.timed(tutor.speech_gate, x)
        assert gate.speech, gate
        text, stt_s = tutor.timed(tutor.transcribe, x, prompt)
        frames, frames_s = tutor.timed(tutor.extract_frames, lesson, t_pause, tutor.tmpdir())
        frames = frames[-n_frames:] if n_frames else []
        t0 = time.monotonic()
        ans = await tutor.answer(lesson, t_pause, text, history, effort=effort, frames=frames, answered=answered)
        llm_s = round(time.monotonic() - t0, 2)
        rec_log = last_llm_record()
        history.append(tutor.QA(t_pause, text, ans.answer))
        row = {
            "qid": qid, "recording": rec, "audio_s": gate.seconds, "t": t_pause, "beat": lesson.beat_at(t_pause).id,
            "transcript": text, "decode_s": decode_s, "gate_s": gate_s, "stt_s": stt_s, "frames_s": frames_s,
            "llm_s": llm_s, "total_s": round(decode_s + gate_s + stt_s + frames_s + llm_s, 2),
            "input_tokens": rec_log.get("input_tokens"), "cache_read": rec_log.get("cache_read_input_tokens"),
            "cache_write": rec_log.get("cache_creation_input_tokens"), "output_tokens": rec_log.get("output_tokens"),
            "cost_usd": rec_log.get("cost_usd"), "answer": ans.model_dump(),
        }
        rows.append(row)
        print(json.dumps({k: v for k, v in row.items() if k != "answer"}), flush=True)
        print("  ANSWER:", ans.answer, "\n  SPOKEN:", ans.spoken, "\n  SEE:", ans.see_beat, flush=True)
    out = HERE / "results" / f"e2e_{effort}_f{n_frames}{'_' + '_'.join(sorted(only)) if only else ''}.json"
    out.write_text(json.dumps({"effort": effort, "frames": n_frames, "stt_warmup_s": warmup_s, "rows": rows}, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    asyncio.run(main())
