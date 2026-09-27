"""Paths and settings shared by every module. Environment variables override the defaults."""

import os
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("EDU_DATA", REPO_DIR / "data")).resolve()
DB_PATH = DATA_DIR / "edu.sqlite"
LESSONS_DIR = DATA_DIR / "lessons"
LLM_LOG = DATA_DIR / "llm_calls.jsonl"
WEB_DIST = REPO_DIR / "web" / "dist"

MODEL = os.environ.get("EDU_MODEL", "claude-opus-5-5")
LLM_CONCURRENCY = int(os.environ.get("EDU_LLM_CONCURRENCY", "4"))

TTS_PROVIDER = os.environ.get("EDU_TTS", "openai")  # "openai" | "say" (explicit offline/dev choice)
TTS_MODEL = "gpt-4o-mini-tts-2025-12-15"
TTS_VOICE = os.environ.get("EDU_TTS_VOICE", "cedar")
TTS_INSTRUCTIONS = (
    "Calm, warm, unhurried explainer in the spirit of 3Blue1Brown. Curious and clear, gentle emphasis on key "
    "terms. Speak at a measured pace, about 150 words per minute. This is one sentence of a longer narration: "
    "keep the same even tone and volume every time, and end it as a plain statement. Never salesy."
)
# `say -r`: the default voice speaks 235 wpm unset; 110 measured about 160 spoken wpm on lesson narration
TTS_SAY_RATE = int(os.environ.get("EDU_TTS_SAY_RATE", "110"))

RENDER_QUALITY = os.environ.get("EDU_RENDER_QUALITY", "h")  # manim -q flag: l | m | h
VIDEO_BG = "#000000"
TEX_BIN = "/Library/TeX/texbin"
