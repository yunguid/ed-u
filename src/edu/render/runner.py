"""Run the probe and the real render of one scene dir inside sandbox-exec, then check what came out."""

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from edu import config
from edu.render import media
from edu.render.probe_runner import DVI_HINT, LATEX_MARKERS, PROBE_BUG_EXIT

HERE = Path(__file__).parent
PYTHON = config.REPO_DIR / ".venv" / "bin" / "python"
TIMEOUT_BASE_S = 60.0
TIMEOUT_PER_SECOND = 3.0
TAIL_LINES = 15
QUALITIES = {"l": (854, 480, 15), "m": (1280, 720, 30), "h": (1920, 1080, 60)}


@dataclass
class ProbeResult:
    ok: bool
    error: dict | None
    issues: list[dict]
    beats: list[dict]
    duration: float


@dataclass
class RenderResult:
    mp4: Path
    duration: float
    timings: dict


class RenderError(Exception):
    """The render failed; category is python|latex|manim|beats|timeout|output, tail the last lines of output."""

    def __init__(self, category: str, tail: str):
        super().__init__(f"{category}: {tail}")
        self.category = category
        self.tail = tail


def _profile(scene_dir: Path) -> str:
    python_real = PYTHON.resolve()
    tex_real = Path(config.TEX_BIN).resolve().parents[1]
    values = {
        "scene_dir": scene_dir, "home": Path.home(), "python": PYTHON, "python_real": python_real,
        "tex_bin": config.TEX_BIN, "tex_real": tex_real,
    }
    for key, value in values.items():
        if '"' in str(value) or "\\" in str(value):
            raise ValueError(f"cannot put {key} path {value} into a sandbox profile")
    return (HERE / "sandbox.sb").read_text().format(**values)


def _env(scene_dir: Path) -> dict[str, str]:
    return {
        "HOME": str(scene_dir),
        "PATH": f"{PYTHON.parent}:/usr/bin:/bin:{config.TEX_BIN}",
        "TMPDIR": str(scene_dir / "tmp"),
        "LANG": "en_US.UTF-8",
        "COLUMNS": "160",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _prepare(scene_dir: Path) -> float:
    """Copy the house files in, reset the temp dir, and return the expected duration from beats.json."""
    for name in ("edscene.py", "probe_runner.py"):
        shutil.copyfile(HERE / name, scene_dir / name)
    (scene_dir / "tmp").mkdir(exist_ok=True)
    beats = json.loads((scene_dir / "beats.json").read_text())["beats"]
    return sum(float(b["duration"]) for b in beats)


def _kill_leftovers(group: int) -> None:
    """SIGKILL every process in `group` and all their descendants, including ones that left for their own group or
    session with setsid. All are stopped first, so none can fork while the tree is collected. macOS keeps no link to a
    process that left the group after its parent exited, so such a process is not found."""
    stopped: set[int] = set()
    while True:
        table = [
            tuple(map(int, line.split()))
            for line in subprocess.run(
                ["/bin/ps", "-axo", "pid=,ppid=,pgid="], capture_output=True, text=True, check=True
            ).stdout.splitlines()
        ]
        children: dict[int, list[int]] = {}
        for pid, ppid, _ in table:
            children.setdefault(ppid, []).append(pid)
        found = {pid for pid, _, pgid in table if pgid == group} | stopped
        todo = list(found)
        while todo:
            for child in children.get(todo.pop(), ()):
                if child not in found:
                    found.add(child)
                    todo.append(child)
        if found == stopped:
            break
        for pid in found - stopped:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGSTOP)
        stopped = found
    for pid in stopped:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


async def _sandboxed(scene_dir: Path, args: list[str], timeout_s: float) -> tuple[int | None, str]:
    """Run PYTHON args in the sandbox with cwd=scene_dir; returncode None means it timed out.

    Output goes to an unlinked temp file rather than a pipe, so a descendant holding it open cannot stretch the wait
    past timeout_s. Whatever the process leaves running when it exits or times out is killed."""
    with tempfile.TemporaryFile() as log:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/sandbox-exec", "-p", _profile(scene_dir), str(PYTHON), *args,
            cwd=scene_dir, env=_env(scene_dir), stdin=asyncio.subprocess.DEVNULL,
            stdout=log, stderr=asyncio.subprocess.STDOUT, start_new_session=True,
        )
        timed_out = False
        try:
            await asyncio.wait_for(proc.wait(), timeout_s)
        except TimeoutError:
            timed_out = True
        finally:
            _kill_leftovers(proc.pid)
            await proc.wait()
        log.seek(0)
        return (None if timed_out else proc.returncode), log.read().decode(errors="replace")


def _timeout(expected_s: float) -> float:
    return TIMEOUT_BASE_S + TIMEOUT_PER_SECOND * expected_s


def _tail(text: str) -> str:
    return "\n".join(text.rstrip().splitlines()[-TAIL_LINES:])


def _failure(output: str, scene_dir: Path) -> tuple[str, str] | None:
    """(category, tail) from the traceback in manim's output (its rich box or a plain one); None if there is none."""
    lines = output.rstrip().splitlines()
    frames = []
    box_end = max((i for i, line in enumerate(lines) if line.startswith("╰")), default=None)
    if box_end is not None:
        body = [line.strip(" │") for line in lines[:box_end]]
        i = 0
        while i < len(body):
            if body[i].startswith("/"):
                header = body[i]
                while not re.search(r"\.py:\d+", header) and i + 1 < len(body):
                    i += 1
                    header += body[i]
                if header.endswith(" in") and i + 1 < len(body):
                    i += 1
                    header += " " + body[i]
                frames.append((header, next((b for b in body[i + 1 :] if b.startswith("❱")), "")))
            i += 1
        error = lines[box_end + 1 :]
    else:
        start = max((i for i, line in enumerate(lines) if line.startswith("Traceback (most recent call last)")), default=None)
        if start is None:
            return None
        for i in range(start + 1, len(lines)):
            m = re.match(r'\s+File "(.+?)", line (\d+), in (\S+)', lines[i])
            if m:
                frames.append((f"{m[1]}:{m[2]} in {m[3]}", lines[i + 1].strip() if i + 1 < len(lines) else ""))
        error = [line for line in lines[start + 1 :] if line and not line.startswith(" ")]
    text = "\n".join(error)
    if error and error[0].split(":")[0].endswith("BeatOrderError"):
        category = "beats"
    elif LATEX_MARKERS.search(text):
        category = "latex"
    elif frames and "/site-packages/manim/" in frames[-1][0]:
        category = "manim"
    else:
        category = "python"
    shown = [f for f in frames if f[0].startswith(f"{scene_dir}/scene.py:")][-1:] + frames[-1:]
    tail = [part for frame in dict.fromkeys(shown) for part in frame if part] + error
    if "converting .dvi files to SVG" in text:
        tail.append(DVI_HINT)
    short = "\n".join(tail[-TAIL_LINES:]).replace(f"{scene_dir}/", "")
    return category, re.sub(r"\S*/site-packages/", "", short)


async def run_probe(scene_dir: Path, scene_class: str) -> ProbeResult:
    """Dry-run the scene in the sandbox; also leaves probe.json in scene_dir."""
    scene_dir = scene_dir.resolve()
    expected = _prepare(scene_dir)
    out_path = scene_dir / "probe.json"
    out_path.unlink(missing_ok=True)
    timeout_s = _timeout(expected)
    code, output = await _sandboxed(scene_dir, ["probe_runner.py", scene_class], timeout_s)
    if code == PROBE_BUG_EXIT:
        raise RuntimeError(f"the probe's layout check crashed (a bug in edu.render, not in the scene):\n{_tail(output)}")
    if code is None:
        data = {"ok": False, "error": {"category": "timeout", "tail": f"the probe did not finish within {timeout_s:.0f} s; "
                "look for an endless loop or a huge amount of work in construct()"}, "issues": [], "beats": [], "duration": 0.0}
        out_path.write_text(json.dumps(data, indent=1))
    elif not out_path.is_file():
        failure = _failure(output, scene_dir)
        if failure is None:
            raise RuntimeError(f"the probe exited {code} without probe.json or a traceback:\n{_tail(output)}")
        data = {"ok": False, "error": {"category": failure[0], "tail": failure[1]}, "issues": [], "beats": [],
                "duration": 0.0}
        out_path.write_text(json.dumps(data, indent=1))
    else:
        data = json.loads(out_path.read_text())
    return ProbeResult(
        ok=bool(data["ok"]), error=data["error"], issues=list(data["issues"]), beats=list(data["beats"]),
        duration=float(data["duration"]),
    )


def _check_output(scene_dir: Path, mp4: Path, quality: str, beat_ids: list[str]) -> RenderResult:
    if not mp4.is_file():
        raise RenderError("output", f"manim exited 0 but {mp4.name} was not written")
    info = media.probe_streams(mp4)
    width, height, fps = QUALITIES[quality]
    video = info["video"]
    if (video["width"], video["height"]) != (width, height) or abs(video["fps"] - fps) > 0.01:
        raise RenderError(
            "output",
            f"{mp4.name} is {video['width']}x{video['height']} at {video['fps']:g} fps, expected {width}x{height} at "
            f"{fps} fps for -q{quality}; the scene must not change the resolution or frame rate",
        )
    if beat_ids and info["audio"] is None:
        raise RenderError("output", f"{mp4.name} has no audio track although the scene has {len(beat_ids)} beats")
    timings_path = scene_dir / "timings.json"
    if not timings_path.is_file():
        raise RenderError("output", "timings.json was not written; the scene must not override tear_down")
    timings = json.loads(timings_path.read_text())
    got = [b["id"] for b in timings["beats"]]
    if got != beat_ids:
        raise RenderError("output", f"timings.json has beats {got}, expected {beat_ids}")
    if abs(timings["duration"] - video["duration"]) > 1.5 / fps:
        raise RenderError(
            "output", f"timings.json says {timings['duration']:.3f} s but the video is {video['duration']:.3f} s"
        )
    return RenderResult(mp4=mp4, duration=video["duration"], timings=timings)


async def render(scene_dir: Path, scene_class: str, quality: str = "h") -> RenderResult:
    """Render scene.py to scene_dir/render.mp4 in the sandbox and verify it; raises RenderError."""
    if quality not in QUALITIES:
        raise ValueError(f"quality must be one of {list(QUALITIES)}, got {quality!r}")
    scene_dir = scene_dir.resolve()
    expected = _prepare(scene_dir)
    beat_ids = [b["id"] for b in json.loads((scene_dir / "beats.json").read_text())["beats"]]
    mp4 = scene_dir / "render.mp4"
    for stale in (mp4, scene_dir / "timings.json"):
        stale.unlink(missing_ok=True)
    timeout_s = _timeout(expected)
    code, output = await _sandboxed(
        scene_dir,
        ["-m", "manim", "render", f"-q{quality}", "--media_dir", str(scene_dir / "media"), "-o", str(mp4),
         "--progress_bar", "none", "--disable_caching", "--silent", "-v", "WARNING", "scene.py", scene_class],
        timeout_s,
    )
    if code is None:
        raise RenderError("timeout", f"the render did not finish within {timeout_s:.0f} s and was killed")
    if code != 0:
        failure = _failure(output, scene_dir)
        if failure is None:
            raise RuntimeError(f"manim exited {code} without a traceback:\n{_tail(output)}")
        raise RenderError(*failure)
    result = _check_output(scene_dir, mp4, quality, beat_ids)
    partials = scene_dir / "media" / "videos"
    if partials.is_dir():
        shutil.rmtree(partials)
    mp4.with_suffix(".wav").unlink(missing_ok=True)
    return result
