"""Measure time-to-first-token for a streamed plain-text tutor answer, and whether the lesson block caches.

usage: python stream_probe.py <qid>...   (run q2 then q3 in one invocation to see the cache read)
Content order: [static lesson block (cache_control), frame images, dynamic block]. Output: results/stream_<qid>.json
"""

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import tutor
from e2e import LESSON, QUESTIONS

HERE = Path(__file__).parent
FORMAT = """

Output format: plain text, 2-5 sentences, inline math as $...$. Then, on its own last line, [[see:<beat id>]] \
or [[see:none]]."""


def run(qid: str) -> dict:
    lesson = tutor.Lesson.load(LESSON)
    _, rec, t, answered = next(q for q in QUESTIONS if q[0] == qid)
    text = tutor.transcribe(tutor.decode(HERE / "samples" / rec), tutor.stt_prompt(lesson.plan))
    frames = tutor.extract_frames(lesson, t, tutor.tmpdir())
    static = tutor.build_static(lesson)
    dynamic = tutor.build_dynamic(lesson, t, text, [], frames, answered)
    content = [{"type": "text", "text": static, "cache_control": {"type": "ephemeral", "ttl": "1h"}}]
    for _, p in frames:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                   "data": base64.b64encode(p.read_bytes()).decode()}})
    content.append({"type": "text", "text": dynamic})
    stdin = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
    cmd = ["claude", "-p", "--model", "claude-opus-5-5", "--effort", "low", "--safe-mode", "--no-session-persistence",
           "--system-prompt", tutor.SYSTEM + FORMAT, "--tools", "", "--input-format", "stream-json",
           "--output-format", "stream-json", "--include-partial-messages", "--verbose"]
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    with tempfile.TemporaryDirectory() as cwd:
        t0 = time.monotonic()
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        proc.stdin.write(stdin)
        proc.stdin.close()
        first_any = first_text = None
        raw = (HERE / "results" / f"stream_raw_{qid}{os.environ.get('PROBE_TAG', '')}.jsonl").open("w")
        chunks, result = [], None
        for line in proc.stdout:
            raw.write(line)
            ev = json.loads(line)
            now = time.monotonic() - t0
            if ev.get("type") == "stream_event":
                first_any = first_any or now
                d = ev["event"].get("delta", {})
                if d.get("type") == "text_delta":
                    first_text = first_text or now
                    chunks.append((round(now, 2), d["text"]))
            elif ev.get("type") == "result":
                result = ev
        proc.wait()
        raw.close()
        total = time.monotonic() - t0
    answer = "".join(c for _, c in chunks)
    first_sentence = next((ts for ts, _ in chunks if "." in "".join(c for tt, c in chunks if tt <= ts)), None)
    usage = result["usage"]
    out = {
        "qid": qid, "transcript": text, "first_event_s": round(first_any, 2), "first_text_s": round(first_text, 2),
        "first_sentence_s": first_sentence, "total_s": round(total, 2), "output_tokens": usage.get("output_tokens"),
        "input_tokens": usage.get("input_tokens"), "cache_read": usage.get("cache_read_input_tokens"),
        "cache_write": usage.get("cache_creation_input_tokens"), "static_chars": len(static), "answer": answer,
    }
    (HERE / "results" / f"stream_{qid}{os.environ.get('PROBE_TAG', '')}.json").write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    for q in sys.argv[1:]:
        r = run(q)
        print(json.dumps({k: v for k, v in r.items() if k != "answer"}))
        print("  ", r["answer"])
