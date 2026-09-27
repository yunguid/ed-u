"""Demo server for the voice tutor prototype and the browser capture probe.

usage: EDU_DATA=<dir> python server.py [port]
  /probe   MediaRecorder capability probe (any browser); ?mic=1 also records from the microphone and uploads
  /demo    theater mock with push-to-talk on the real delaunay1 lesson
"""

import asyncio
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import tutor
from e2e import LESSON

HERE = Path(__file__).parent
OUT = HERE / "results" / "browser"
OUT.mkdir(parents=True, exist_ok=True)
EXT = {"audio/webm": ".webm", "audio/mp4": ".mp4", "audio/ogg": ".ogg", "audio/wav": ".wav"}

lesson = tutor.Lesson.load(LESSON)
STT_PROMPT = tutor.stt_prompt(lesson.plan)
# MLX keeps per-thread GPU streams, so every STT call runs on this one thread.
stt_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")


async def on_stt_thread(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(stt_thread, fn, *args)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    t = time.monotonic()
    await on_stt_thread(tutor.transcribe, tutor.decode(HERE / "samples" / "q4_Samantha_clean.wav"), None)
    print(f"stt warm in {time.monotonic() - t:.2f} s", flush=True)
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/probe")
def probe_page():
    return FileResponse(HERE / "web" / "probe.html")


@app.get("/demo")
def demo_page():
    return FileResponse(HERE / "web" / "demo.html")


@app.post("/api/probe")
async def probe_result(request: Request):
    data = await request.json()
    name = data.get("browser", "unknown")
    (OUT / f"probe_{name}.json").write_text(json.dumps(data, indent=1))
    print("probe", name, json.dumps(data)[:400], flush=True)
    return {"ok": True}


@app.post("/api/upload")
async def upload(request: Request, name: str):
    body = await request.body()
    mime = request.headers.get("content-type", "").split(";")[0]
    path = OUT / f"{name}{EXT.get(mime, '.bin')}"
    path.write_bytes(body)
    return {"path": str(path), "bytes": len(body), "mime": request.headers.get("content-type")}


@app.post("/api/transcribe")
async def transcribe(request: Request):
    body = await request.body()
    mime = request.headers.get("content-type", "").split(";")[0]
    with tempfile.NamedTemporaryFile(suffix=EXT.get(mime, ".bin"), dir=OUT, delete=False) as f:
        f.write(body)
    t0 = time.monotonic()
    x = tutor.decode(Path(f.name))
    gate = tutor.speech_gate(x)
    t1 = time.monotonic()
    text = await on_stt_thread(tutor.transcribe, x, STT_PROMPT) if gate.speech else ""
    t2 = time.monotonic()
    Path(f.name).unlink()  # audio is not kept once transcribed
    return {
        "text": text, "speech": gate.speech, "voiced_s": gate.voiced_s, "audio_s": gate.seconds,
        "bytes": len(body), "mime": request.headers.get("content-type"),
        "decode_gate_s": round(t1 - t0, 3), "stt_s": round(t2 - t1, 3),
    }


class Ask(BaseModel):
    t: float
    question: str
    history: list[dict] = []
    answered: list[str] = []


@app.post("/api/ask")
async def ask(body: Ask):
    t0 = time.monotonic()
    frames = tutor.extract_frames(lesson, body.t, tutor.tmpdir())
    t1 = time.monotonic()
    history = [tutor.QA(h["t"], h["question"], h["answer"]) for h in body.history]
    try:
        ans = await tutor.answer(lesson, body.t, body.question, history, effort="low", frames=frames,
                                 answered=set(body.answered))
    except tutor.llm.LLMError as e:
        raise HTTPException(502, f"tutor call failed: {e.kind}") from None
    t2 = time.monotonic()
    see = next((b for b in lesson.beats if b.id == ans.see_beat), None)
    return {**ans.model_dump(), "see_time": see.start if see else None,
            "frames_s": round(t1 - t0, 3), "llm_s": round(t2 - t1, 2)}


@app.post("/api/speak")
async def speak(request: Request):
    """Local stand-in for OpenAI TTS (the key returns 401): macOS say -> wav."""
    text = (await request.json())["text"]
    with tempfile.TemporaryDirectory() as tmp:
        aiff, wav = Path(tmp) / "a.aiff", Path(tmp) / "a.wav"
        t = time.monotonic()
        subprocess.run(["say", "-o", str(aiff), text], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(aiff), "-ar", "24000", str(wav)], check=True)
        dt = time.monotonic() - t
        return Response(wav.read_bytes(), media_type="audio/wav", headers={"x-tts-seconds": f"{dt:.3f}"})


app.mount("/lesson", StaticFiles(directory=LESSON), name="lesson")
app.mount("/fonts", StaticFiles(directory="/Users/luke/Atlas/Projects/ed-u/web/node_modules/@fontsource-variable"), name="fonts")
app.mount("/katex", StaticFiles(directory="/Users/luke/Atlas/Projects/ed-u/web/node_modules/katex/dist"), name="katex")

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8790, log_level="warning")
