"""edu.tts: real `say` + ffmpeg, and the OpenAI path against a local stand-in for the speech endpoint."""

import asyncio
import json
import math
import struct
import subprocess
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from edu import config, tts

SECRET = "sk-test-SECRETKEY1234"


def _streamed_wav(seconds: float, rate: int = 24000, amplitude: int = 8000) -> bytes:
    """A 16-bit mono wav whose RIFF and data sizes are 0xFFFFFFFF, as streamed TTS responses carry."""
    samples = b"".join(
        struct.pack("<h", int(amplitude * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(seconds * rate))
    )
    fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, rate, rate * 2, 2, 16)
    return b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE" + fmt + b"data" + struct.pack("<I", 0xFFFFFFFF) + samples


def _probe(path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels:format=duration",
         "-of", "json", str(path)],
        capture_output=True, check=True, text=True,
    ).stdout
    data = json.loads(out)
    return {**data["streams"][0], "duration": float(data["format"]["duration"])}


@pytest.fixture
def speech_server(monkeypatch, tmp_path):
    requests: list[dict] = []
    state = {"status": 200, "silent": 0}  # silent: how many of the next responses are silent audio

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if state["status"] == 401:
                body = json.dumps({"error": {
                    "message": f"Incorrect API key provided: {SECRET[:7]}***{SECRET[-4:]}.",
                    "type": "invalid_request_error", "code": "invalid_api_key",
                }}).encode()
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
            else:
                body = _streamed_wav(1.0, amplitude=0 if state["silent"] else 8000)
                state["silent"] = max(state["silent"] - 1, 0)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setattr(config, "TTS_PROVIDER", "openai")
    monkeypatch.setattr(tts, "CACHE_DIR", tmp_path / "cache")
    yield requests, state
    server.shutdown()


def test_openai_wav_with_bogus_header_is_normalized_and_cached(speech_server, tmp_path, monkeypatch):
    requests, _ = speech_server
    duration = asyncio.run(tts.synthesize("A calm sentence.", tmp_path / "a.wav"))
    info = _probe(tmp_path / "a.wav")
    assert (info["codec_name"], info["sample_rate"], info["channels"]) == ("pcm_s16le", "48000", 1)
    assert duration == pytest.approx(1.0, abs=0.01) and info["duration"] == pytest.approx(1.0, abs=0.01)
    (req,) = requests
    assert req["model"] == config.TTS_MODEL and req["voice"] == config.TTS_VOICE
    assert req["instructions"] == config.TTS_INSTRUCTIONS and req["response_format"] == "wav"
    assert req["input"] == "A calm sentence."

    asyncio.run(tts.synthesize("A calm sentence.", tmp_path / "b.wav"))
    assert len(requests) == 1 and (tmp_path / "b.wav").read_bytes() == (tmp_path / "a.wav").read_bytes()
    monkeypatch.setattr(config, "TTS_VOICE", "marin")
    asyncio.run(tts.synthesize("A calm sentence.", tmp_path / "c.wav"))
    assert len(requests) == 2
    # a delivery rewrite (pace, tone) must re-synthesize cached sentences, not replay the old read
    monkeypatch.setattr(config, "TTS_INSTRUCTIONS", "Speak slowly.")
    asyncio.run(tts.synthesize("A calm sentence.", tmp_path / "d.wav"))
    assert len(requests) == 3 and requests[-1]["instructions"] == "Speak slowly."


def test_a_silent_response_is_synthesized_again_and_never_cached(speech_server, tmp_path):
    requests, state = speech_server
    state["silent"] = 1
    duration = asyncio.run(tts.synthesize("No.", tmp_path / "a.wav"))
    assert len(requests) == 2 and duration == pytest.approx(1.0, abs=0.01)
    asyncio.run(tts.synthesize("No.", tmp_path / "b.wav"))  # the cache now holds the spoken take
    assert len(requests) == 2 and (tmp_path / "b.wav").read_bytes() == (tmp_path / "a.wav").read_bytes()


def test_a_sentence_that_stays_silent_fails_without_poisoning_the_cache(speech_server, tmp_path):
    requests, state = speech_server
    state["silent"] = 99
    with pytest.raises(tts.TTSError, match="silent"):
        asyncio.run(tts.synthesize("No.", tmp_path / "a.wav"))
    assert len(requests) == tts.SILENT_ATTEMPTS and not list(tts.CACHE_DIR.glob("*.wav"))
    state["silent"] = 0
    asyncio.run(tts.synthesize("No.", tmp_path / "a.wav"))  # a later resume asks again instead of replaying silence
    assert len(requests) == tts.SILENT_ATTEMPTS + 1


def test_openai_401_names_the_variable_without_leaking_the_key(speech_server, tmp_path):
    _, state = speech_server
    state["status"] = 401
    with pytest.raises(tts.TTSError) as err:
        asyncio.run(tts.synthesize("Hello.", tmp_path / "x.wav"))
    rendered = "".join(traceback.format_exception(err.value))
    assert "OPENAI_API_KEY" in str(err.value) and "401" in str(err.value)
    assert SECRET[-4:] not in rendered and SECRET[:7] not in rendered
    assert not (tmp_path / "x.wav").exists()


def test_say_provider_writes_48k_mono_pcm(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "TTS_PROVIDER", "say")
    monkeypatch.setattr(tts, "CACHE_DIR", tmp_path / "cache")
    duration = asyncio.run(tts.synthesize("-Where will the cloth tear first?", tmp_path / "s.wav"))
    info = _probe(tmp_path / "s.wav")
    assert (info["codec_name"], info["sample_rate"], info["channels"]) == ("pcm_s16le", "48000", 1)
    assert 1.0 < duration < 6.0 and duration == pytest.approx(info["duration"], abs=0.01)


def test_say_speaks_at_the_configured_rate_and_caches_each_rate_apart(monkeypatch, tmp_path):
    # unset, `say` speaks about 230 wpm (v1 lessons ran at 211 wpm); the rate must reach `say` and the cache key
    monkeypatch.setattr(config, "TTS_PROVIDER", "say")
    monkeypatch.setattr(tts, "CACHE_DIR", tmp_path / "cache")
    text = "The firm pays one hundred million dollars for the company, and only thirty million is its own money."
    seconds = {}
    for rate in (110, 300):
        monkeypatch.setattr(config, "TTS_SAY_RATE", rate)
        seconds[rate] = asyncio.run(tts.synthesize(text, tmp_path / f"{rate}.wav"))
    assert seconds[110] > 1.5 * seconds[300]
    assert len(list(tts.CACHE_DIR.glob("*.wav"))) == 2
