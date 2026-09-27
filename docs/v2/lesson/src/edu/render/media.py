"""ffmpeg/ffprobe helpers: stream info, audio padding, concatenation, frame grabs and WebVTT captions.

Timing facts these rely on (measured with ffmpeg 7.1.1 and manim 0.21):
- manim's mp4 carries AAC encoder priming (1024 samples) as real audio with no edit list, so its narration
  plays 21.3 ms late; pad_audio_to_video removes it.
- The concat demuxer shifts the whole output by the first file's hidden audio priming (+21.3 ms) and decoding
  each AAC segment adds up to one AAC frame of end padding. So concat copies the video losslessly but joins
  the audio as PCM, each part cut to its segment's exact video length, and encodes it once.
"""

import json
import math
import re
import subprocess
import tempfile
from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
AUDIO_ARGS = ["-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
AAC_PRIMING_SAMPLES = 1024
# The player shows at most two caption lines (web/src/styles/theater.css, .captions__text: 18 px, 62ch wide) and
# cuts off the rest; a 1440 px window fits about 165 characters, a narrower one less.
CAPTION_CHARS = 100


class MediaError(Exception):
    """An ffmpeg/ffprobe step failed or its output is unusable."""


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-10:])
        raise MediaError(f"{Path(cmd[0]).name} exited {proc.returncode}: {tail}")
    return proc.stdout


def probe_streams(path: Path) -> dict:
    """{"video": {codec, width, height, fps, start, duration, frames} | None,
    "audio": {codec, rate, channels, duration, first_pts} | None, "duration": container seconds}."""
    raw = json.loads(_run([
        FFPROBE, "-v", "error", "-show_entries",
        "stream=codec_type,codec_name,width,height,r_frame_rate,start_time,duration,nb_frames,sample_rate,channels"
        ":format=duration", "-of", "json", str(path),
    ]))
    info = {"video": None, "audio": None, "duration": float(raw["format"]["duration"])}
    for s in raw["streams"]:
        if s["codec_type"] == "video" and info["video"] is None:
            info["video"] = {
                "codec": s["codec_name"], "width": s["width"], "height": s["height"],
                "fps": float(Fraction(s["r_frame_rate"])), "start": float(s.get("start_time", 0)),
                "duration": float(s.get("duration", info["duration"])), "frames": int(s.get("nb_frames", 0)),
            }
        elif s["codec_type"] == "audio" and info["audio"] is None:
            first = json.loads(_run([
                FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries", "packet=pts_time",
                "-read_intervals", "%+#1", "-of", "json", str(path),
            ]))["packets"]
            info["audio"] = {
                "codec": s["codec_name"], "rate": int(s["sample_rate"]), "channels": s["channels"],
                "duration": float(s.get("duration", info["duration"])),
                "first_pts": float(first[0]["pts_time"]) if first else 0.0,
            }
    return info


def duration(path: Path) -> float:
    """Seconds of the video stream if there is one (what concatenation offsets add up), else of the container."""
    info = probe_streams(path)
    return info["video"]["duration"] if info["video"] else info["duration"]


def pad_audio_to_video(src: Path, dst: Path) -> None:
    """Copy the video; make the audio start on time and last exactly as long: pad, trim, or add a silent track."""
    info = probe_streams(src)
    if info["video"] is None:
        raise MediaError(f"{src} has no video stream")
    length = f"{info['video']['duration']:.6f}"
    audio = info["audio"]
    if audio:
        baked_priming = audio["codec"] == "aac" and audio["first_pts"] >= 0
        trim = f"atrim=start_sample={AAC_PRIMING_SAMPLES},asetpts=PTS-STARTPTS," if baked_priming else ""
        cmd = [FFMPEG, "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0", "-af", f"{trim}apad"]
    else:
        cmd = [FFMPEG, "-v", "error", "-y", "-i", str(src), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
               "-map", "0:v:0", "-map", "1:a:0"]
    _run([*cmd, "-c:v", "copy", *AUDIO_ARGS, "-t", length, str(dst)])


def concat(mp4s: list[Path], dst: Path) -> None:
    """Join padded segments into a faststart mp4 whose timeline is exactly the segments' video lengths end to end.

    The video is copied (-c copy); the audio is cut per segment to its video length and encoded once.
    All segments must share codec, size and frame rate.
    """
    if not mp4s:
        raise MediaError("nothing to concatenate")
    infos = [probe_streams(p) for p in mp4s]
    shapes = []
    for p, info in zip(mp4s, infos):
        v, a = info["video"], info["audio"]
        if v is None or a is None:
            raise MediaError(f"{p} needs both a video and an audio stream; run pad_audio_to_video first")
        shapes.append((v["codec"], v["width"], v["height"], round(v["fps"], 3)))
    if len(set(shapes)) > 1:
        detail = "; ".join(f"{p.name}: {s}" for p, s in zip(mp4s, shapes))
        raise MediaError(f"segments differ in codec, size or frame rate and cannot be joined: {detail}")
    with tempfile.TemporaryDirectory() as tmp:
        listing = Path(tmp) / "list.txt"
        listing.write_text("".join("file '" + str(p.resolve()).replace("'", "'\\''") + "'\n" for p in mp4s))
        video = Path(tmp) / "video.mp4"
        _run([FFMPEG, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
              "-map", "0:v:0", "-c", "copy", str(video)])
        inputs, parts = [], []
        for i, (p, info) in enumerate(zip(mp4s, infos)):
            samples = round(info["video"]["duration"] * 48000)
            inputs += ["-i", str(p)]
            parts.append(f"[{i + 1}:a:0]aresample=48000,atrim=end_sample={samples},apad=whole_len={samples}[a{i}]")
        joined = "".join(f"[a{i}]" for i in range(len(mp4s)))
        graph = ";".join(parts) + f";{joined}concat=n={len(mp4s)}:v=0:a=1[a]"
        _run([FFMPEG, "-v", "error", "-y", "-i", str(video), *inputs, "-filter_complex", graph,
              "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", *AUDIO_ARGS, "-movflags", "+faststart", str(dst)])
    total = sum(info["video"]["duration"] for info in infos)
    got = probe_streams(dst)["video"]
    if got["start"] != 0 or abs(got["duration"] - total) > 1 / got["fps"]:
        raise MediaError(f"{dst} video starts at {got['start']} s and lasts {got['duration']} s, expected 0 and {total} s")


def extract_frames(mp4: Path, shots: Iterable[tuple[str, float]], out_dir: Path) -> list[Path]:
    """Save the frame on screen at each time t as out_dir/<name>.png; t is clamped to the last frame."""
    video = probe_streams(mp4)["video"]
    fps = video["fps"]
    frames = video["frames"] or round(video["duration"] * fps)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, t in shots:
        index = min(max(math.floor((t - video["start"]) * fps + 1e-6), 0), frames - 1)
        seek = max(video["start"] + (index - 0.25) / fps, 0.0)
        out = out_dir / f"{name}.png"
        out.unlink(missing_ok=True)
        _run([FFMPEG, "-v", "error", "-y", "-ss", f"{seek:.6f}", "-i", str(mp4), "-frames:v", "1", str(out)])
        if not out.is_file():
            raise MediaError(f"ffmpeg wrote no frame at t={t} from {mp4}")
        paths.append(out)
    return paths


def caption_cues(start: float, end: float, text: str, max_chars: int = CAPTION_CHARS) -> list[tuple[float, float, str]]:
    """Split one beat's narration into back-to-back cues of at most max_chars (whole words, sentences kept together
    when they fit), each timed in proportion to its length within [start, end]."""
    chunks: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        if chunks and len(chunks[-1]) + 1 + len(sentence) <= max_chars:
            chunks[-1] += " " + sentence
        elif len(sentence) <= max_chars:
            chunks.append(sentence)
        else:
            parts = math.ceil(len(sentence) / max_chars)
            limit = math.ceil(len(sentence) / parts)
            while len(pieces := _pack(sentence.split(), limit)) > parts and limit < max_chars:
                limit += 1
            chunks += pieces
    total = sum(len(c) for c in chunks)
    cues, done = [], 0
    for chunk in chunks:
        a = start + (end - start) * done / total
        done += len(chunk)
        cues.append((a, start + (end - start) * done / total, chunk))
    return cues


def sentence_cues(start: float, end: float, spoken: list[dict], sentences: list[str]) -> list[tuple[float, float, str]]:
    """One cue per sentence of a beat that runs from start to end in the video: each shows from its first word
    (start + its offset in the beat's narration) until the next sentence starts; the last one lasts until end."""
    starts = [start + s["start"] for s in spoken]
    return [(a, b, text) for a, b, text in zip(starts, [*starts[1:], end], sentences)]


def _pack(words: list[str], limit: int) -> list[str]:
    """Greedy line fill: consecutive words joined into pieces of at most `limit` characters."""
    pieces: list[str] = []
    for word in words:
        if pieces and len(pieces[-1]) + 1 + len(word) <= limit:
            pieces[-1] += " " + word
        else:
            pieces.append(word)
    return pieces


def _stamp(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def write_vtt(cues: Iterable[tuple[float, float, str]], path: Path) -> None:
    """Write (start, end, text) cues as a WebVTT file."""
    blocks = ["WEBVTT"]
    for start, end, text in cues:
        body = " ".join(text.split()).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        blocks.append(f"{_stamp(start)} --> {_stamp(end)}\n{body}")
    path.write_text("\n\n".join(blocks) + "\n")
