"""Dry-run probe, copied into each scene dir and run there: `python probe_runner.py SceneClass`.

Runs construct() with animations skipped, checks the layout after every play/wait, and writes probe.json:
{"ok", "error": {"category": "python|latex|manim|beats|timeout", "tail"} | null,
 "issues": [{"kind": "off_frame|text_overlap|stale_overlap", "beat_id", "objects", "detail", "severity"}],
 "beats": [{"id", "start", "end", "audio", "overrun"}], "duration"}
ok is false when there is an error, a must_fix issue, or a beat whose animation outlasts its audio by more than
OVERRUN_TOLERANCE seconds (that beat's "overrun" > 0). "audio" is the narration length in seconds.
A crash in the probe's own layout check is not blamed on the scene: it exits PROBE_BUG_EXIT and writes nothing.
"""

import importlib
import itertools
import json
import re
import sys
import traceback
from pathlib import Path

OVERRUN_TOLERANCE = 0.25
TAIL_LINES = 15
DIMMED = 0.4
INVISIBLE = 0.05
PROBE_BUG_EXIT = 3

LATEX_MARKERS = re.compile(r"latex error converting to dvi|converting \.dvi files to SVG|No such file or directory: 'latex'")
DVI_HINT = (
    "Hint: this dvisvgm message is misleading. It almost always means an unescaped % (a TeX comment) in a "
    "MathTex/Tex string, which comments out the rest of the line; write \\% instead."
)


def _tail(exc: BaseException) -> str:
    """The last TAIL_LINES of the traceback, always with the innermost scene.py frame, plus LaTeX log errors."""
    import manim

    text = "".join(traceback.format_exception(exc)).rstrip()
    text = text.replace(f"{Path.cwd()}/", "").replace(f"{Path(manim.__file__).parents[1]}/", "")
    lines = text.splitlines()
    tail = lines[-TAIL_LINES:]
    scene_frames = [i for i, line in enumerate(lines) if line.startswith('  File "scene.py"')]
    if scene_frames and scene_frames[-1] < len(lines) - TAIL_LINES:
        i = scene_frames[-1]
        tail = [*lines[i : i + 2], "  ...", *tail]
    message = str(exc)
    if "converting .dvi files to SVG" in message:
        tail.append(DVI_HINT)
    log = re.search(r"log file: ([^\r\n]+\.log)", message)
    if log and Path(log.group(1)).is_file():
        log_lines = Path(log.group(1)).read_text(errors="replace").splitlines()
        for i, line in enumerate(log_lines):
            if line.startswith("!"):
                tail += ["LaTeX log:", *log_lines[i : i + 4]]
                break
    return "\n".join(tail)


def categorize(exc: BaseException) -> str:
    """beats | latex | manim | python, from the exception type, its message and where it was raised."""
    import manim

    if type(exc).__name__ == "BeatOrderError":
        return "beats"
    frames = traceback.extract_tb(exc.__traceback__)
    if LATEX_MARKERS.search(str(exc)) or any(f.filename.endswith("tex_file_writing.py") for f in frames):
        return "latex"
    manim_dir = str(Path(manim.__file__).parent)
    if frames and frames[-1].filename.startswith(manim_dir):
        return "manim"
    return "python"


def _describe(m) -> str:
    name = type(m).__name__
    for attr in ("original_text", "tex_string", "number"):
        value = getattr(m, attr, None)
        if value is not None and value != "":
            value = " ".join(str(value).split())
            return f"{name}({value[:40] + '...' if len(value) > 40 else value!r})"
    return name


def _fmt(box) -> str:
    x0, y0, x1, y1 = box
    return f"x[{x0:.2f}, {x1:.2f}] y[{y0:.2f}, {y1:.2f}]"


class Probe:
    """Patches manim so every play/wait advances time by whole frames, as the real render does (a skipped
    animation would otherwise count its exact run_time), and is followed by a layout check."""

    def __init__(self):
        import manim
        from manim.mobject.types.image_mobject import AbstractImageMobject

        self.m = manim
        self.solid = (AbstractImageMobject, manim.PMobject)
        self.texty = (manim.Text, manim.MarkupText, manim.Paragraph, manim.SingleStringMathTex, manim.DecimalNumber, manim.Code)
        self.containers = (manim.CoordinateSystem, manim.NumberLine)
        self.annotations = (
            manim.Line, manim.ArcBetweenPoints, manim.Brace, manim.BraceLabel, manim.SurroundingRectangle,
            manim.Cross, manim.Angle, manim.Elbow, manim.Dot,
        )
        self.full_frame = (manim.NumberPlane, manim.ScreenRectangle)
        self.issues: list[dict] = []
        self._seen_issue: set = set()
        self.first_seen: dict[int, tuple] = {}
        self.targets: dict[int, tuple] = {}
        self.scene = None
        self.bug: Exception | None = None
        self._last_state: tuple | None = None
        cfg = manim.config
        self.safe = (-cfg.frame_width / 2 + 0.5, -cfg.frame_height / 2 + 0.5, cfg.frame_width / 2 - 0.5, cfg.frame_height / 2 - 0.5)

    @staticmethod
    def _is_frozen(scene) -> bool:
        fn = getattr(scene, "is_current_animation_frozen_frame", None)
        if not callable(fn):
            return False
        if hasattr(scene, "animations") and not scene.animations:
            return False
        return bool(fn())

    def install(self) -> None:
        import numpy as np

        m = self.m
        probe = self
        original_play = m.Scene.play

        def play(scene, *args, **kwargs):
            original_play(scene, *args, **kwargs)
            dt = 1 / m.config.frame_rate
            if probe._is_frozen(scene):
                frames = int(scene.duration / dt)
            else:
                frames = len(np.arange(0, scene.duration, dt))
            scene.renderer.time += frames * dt - scene.duration
            probe.scene = scene
            try:
                probe.check(scene)
            except Exception as exc:
                probe.bug = exc
                raise

        m.Scene.play = play
        for name in ("next_to", "move_to", "align_to"):
            original = getattr(m.Mobject, name)

            def placed(mob, target, *args, _original=original, **kwargs):
                if isinstance(target, m.Mobject):
                    probe.targets.setdefault(id(mob), (mob, set()))[1].add(id(target))
                    probe.targets.setdefault(id(target), (target, set()))
                return _original(mob, target, *args, **kwargs)

            setattr(m.Mobject, name, placed)

    def _opacity(self, f) -> float:
        if not f.has_points():
            return 0.0
        if isinstance(f, self.m.VMobject):
            fill = float(f.get_fill_opacities().max(initial=0))
            stroke = float(f.get_stroke_opacities().max(initial=0)) if f.get_stroke_width() > 0 else 0.0
            return max(fill, stroke)
        if isinstance(f, self.solid):
            return 1.0
        return 0.0

    def _visible_members(self, m) -> list:
        return [f for f in m.get_family() if self._opacity(f) > INVISIBLE]

    def _box(self, members):
        pts = [f.points for f in members if len(f.points)]
        if not pts:
            return None
        import numpy as np

        allp = np.concatenate(pts)
        return float(allp[:, 0].min()), float(allp[:, 1].min()), float(allp[:, 0].max()), float(allp[:, 1].max())

    def _units(self, m, chain=()):
        if type(m) in (self.m.VGroup, self.m.Group):
            for s in m.submobjects:
                yield from self._units(s, (*chain, m))
        else:
            yield m, (*chain, m)

    def _texts(self, m, chain=()):
        if isinstance(m, self.texty):
            yield m, (*chain, m)
        else:
            for s in m.submobjects:
                yield from self._texts(s, (*chain, m))

    def _add(self, kind, beat_id, objects, detail, severity, t) -> None:
        key = (kind, tuple(objects))
        if key in self._seen_issue:
            return
        self._seen_issue.add(key)
        self.issues.append(
            {"kind": kind, "beat_id": beat_id, "objects": objects, "detail": f"t={t:.2f}s: {detail}", "severity": severity}
        )

    def _related(self, a_chain, b_chain) -> bool:
        if a_chain[0] is b_chain[0]:
            return True
        a_scope = {id(x) for x in a_chain} | {id(f) for f in a_chain[-1].get_family()}
        b_scope = {id(x) for x in b_chain} | {id(f) for f in b_chain[-1].get_family()}
        for mine, other in ((a_chain[-1], b_scope), (b_chain[-1], a_scope)):
            for f in mine.get_family():
                entry = self.targets.get(id(f))
                if entry and entry[1] & other:
                    return True
        return False

    def _crosses(self, shape, box) -> bool:
        """True if a visible, non-text part of `shape` draws inside `box` (stroke path or filled area)."""
        import numpy as np

        x0, y0, x1, y1 = box
        stack = [shape]
        while stack:
            f = stack.pop()
            if isinstance(f, self.texty):
                continue
            stack.extend(f.submobjects)
            if not isinstance(f, self.m.VMobject) or self._opacity(f) <= INVISIBLE or len(f.points) < 4:
                continue
            if float(f.get_fill_opacities().max(initial=0)) > 0.2:
                fb = self._box([f])
                ix = min(fb[2], x1) - max(fb[0], x0)
                iy = min(fb[3], y1) - max(fb[1], y0)
                if ix > 0 and iy > 0 and ix * iy > 0.3 * (x1 - x0) * (y1 - y0):
                    return True
            if f.get_stroke_width() <= 0 or float(f.get_stroke_opacities().max(initial=0)) <= INVISIBLE:
                continue
            n = len(f.points) // 4 * 4
            curves = f.points[:n, :2].reshape(-1, 4, 2)
            t = np.linspace(0, 1, 9)[None, :, None]
            p0, p1, p2, p3 = (curves[:, i][:, None, :] for i in range(4))
            samples = (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t**2 * p2 + t**3 * p3
            p = samples[:, :-1].reshape(-1, 2)
            d = samples[:, 1:].reshape(-1, 2) - p
            lo, hi = np.zeros(len(p)), np.ones(len(p))
            hit = np.ones(len(p), dtype=bool)
            with np.errstate(divide="ignore", invalid="ignore"):
                for pk, qk in ((-d[:, 0], p[:, 0] - x0), (d[:, 0], x1 - p[:, 0]), (-d[:, 1], p[:, 1] - y0), (d[:, 1], y1 - p[:, 1])):
                    r = qk / pk
                    hit &= ~((pk == 0) & (qk < 0))
                    lo = np.where(pk < 0, np.maximum(lo, r), lo)
                    hi = np.where(pk > 0, np.minimum(hi, r), hi)
            if np.any(hit & (lo <= hi)):
                return True
        return False

    def check(self, scene) -> None:
        beat_id = getattr(scene, "_open_beat", None)
        epoch = getattr(scene, "_next_beat", 0)
        state = (epoch, tuple(id(m) for m in scene.mobjects))
        if self._is_frozen(scene) and state == self._last_state:
            return
        self._last_state = state
        t = scene.time
        sx0, sy0, sx1, sy1 = self.safe

        units = []
        for top in scene.mobjects:
            for unit, chain in self._units(top):
                if self._opacity_of(unit) <= INVISIBLE:
                    continue
                box = self._box(self._visible_members(unit))
                if box is None:
                    continue
                self.first_seen.setdefault(id(unit), (unit, epoch))
                units.append((unit, chain, box))

        for unit, _, box in units:
            if isinstance(unit, self.full_frame):
                continue
            x0, y0, x1, y1 = box
            over = max(sx0 - x0, x1 - sx1, sy0 - y0, y1 - sy1)
            if over > 0.01:
                severe = over > 0.25 and not (isinstance(unit, self.m.Line) and not isinstance(unit, self.m.NumberLine))
                self._add(
                    "off_frame", beat_id, [_describe(unit)],
                    f"{_describe(unit)} spans {_fmt(box)}, {over:.2f} beyond the safe area {_fmt(self.safe)}. "
                    "Shrink it (fit_width/to_region) or move it inside.",
                    "must_fix" if severe else "nice_to_have", t,
                )

        texts = []
        for top in scene.mobjects:
            for unit, chain in self._texts(top):
                members = self._visible_members(unit)
                box = self._box(members)
                if box is None:
                    continue
                self.first_seen.setdefault(id(unit), (unit, epoch))
                boxed = any(isinstance(c, self.containers) for c in chain[:-1])
                texts.append((unit, chain, box, self._opacity_of(unit), boxed))

        for (a, ac, ab, aop, abox), (b, bc, bb, bop, bbox_) in itertools.combinations(texts, 2):
            if abox and bbox_ and ac[0] is bc[0]:
                continue
            ix = min(ab[2], bb[2]) - max(ab[0], bb[0])
            iy = min(ab[3], bb[3]) - max(ab[1], bb[1])
            if ix <= 0 or iy <= 0:
                continue
            area = min((ab[2] - ab[0]) * (ab[3] - ab[1]), (bb[2] - bb[0]) * (bb[3] - bb[1])) or 1e-9
            coverage = ix * iy / area
            if coverage < 0.02:
                continue
            severity = "must_fix" if coverage >= 0.10 and min(aop, bop) > DIMMED else "nice_to_have"
            move = f"{iy:.2f} vertically" if iy <= ix else f"{ix:.2f} horizontally"
            self._add(
                "text_overlap", beat_id, [_describe(a), _describe(b)],
                f"{_describe(a)} at {_fmt(ab)} overlaps {_describe(b)} at {_fmt(bb)} (coverage {coverage:.2f}); "
                f"separate them by at least {move} (next_to/arrange with buff >= 0.3), or remove one first.",
                severity, t,
            )

        for text, tchain, tbox, top_, _ in texts:
            t_epoch = self.first_seen[id(text)][1]
            inset = min(0.05, (tbox[2] - tbox[0]) / 4, (tbox[3] - tbox[1]) / 4)
            inner = (tbox[0] + inset, tbox[1] + inset, tbox[2] - inset, tbox[3] - inset)
            for shape, schain, sbox in units:
                if isinstance(shape, (*self.texty, *self.annotations, *self.full_frame)):
                    continue
                if any(c is shape for c in tchain):
                    continue
                s_epoch = self.first_seen[id(shape)][1]
                if s_epoch == t_epoch or epoch not in (s_epoch, t_epoch):
                    continue
                old_opacity = top_ if s_epoch == epoch else self._opacity_of(shape)
                if old_opacity <= DIMMED or self._related(tchain, schain):
                    continue
                if self._crosses(shape, inner):
                    new, old = (shape, text) if s_epoch == epoch else (text, shape)
                    self._add(
                        "stale_overlap", beat_id, [_describe(new), _describe(old)],
                        f"new {_describe(new)} draws over {_describe(old)} left on screen from an earlier beat "
                        f"(text at {_fmt(tbox)}). FadeOut/clear_stage the old object first, dim it with "
                        "set_opacity(0.3), or place the new one elsewhere.",
                        "must_fix", t,
                    )

    def _opacity_of(self, m) -> float:
        return max((self._opacity(f) for f in m.get_family()), default=0.0)


def main(scene_class: str) -> None:
    cwd = Path.cwd()
    result = {"ok": False, "error": None, "issues": [], "beats": [], "duration": 0.0}
    probe = None
    try:
        beats_spec = json.loads(Path("beats.json").read_text())
        from manim import config

        config.media_dir = str(cwd / "media")
        config.dry_run = True
        config.disable_caching = True
        config.progress_bar = "none"
        config.verbosity = "ERROR"
        config.frame_rate = beats_spec["fps"]
        sys.path.insert(0, str(cwd))
        import edscene

        probe = Probe()
        probe.install()
        module = importlib.import_module("scene")
        cls = getattr(module, scene_class, None)
        if not (isinstance(cls, type) and issubclass(cls, edscene.EdScene)):
            raise TypeError(f"scene.py has no class {scene_class} that subclasses EdScene")
        scene = cls(skip_animations=True)
        probe.scene = scene
        scene.render()
    except BaseException as exc:
        result["error"] = {"category": categorize(exc), "tail": _tail(exc)}
    if probe and probe.bug:
        traceback.print_exception(probe.bug)
        sys.exit(PROBE_BUG_EXIT)
    scene = probe.scene if probe else None
    if scene is not None:
        for b in getattr(scene, "beat_log", []):
            overrun = b["body"] - b["audio"]
            result["beats"].append({
                "id": b["id"], "start": round(b["start"], 3), "end": round(b["end"], 3), "audio": round(b["audio"], 3),
                "overrun": round(overrun, 3) if overrun > OVERRUN_TOLERANCE else 0.0,
            })
        result["duration"] = round(scene.time, 3)
    if probe:
        result["issues"] = probe.issues
    result["ok"] = (
        result["error"] is None
        and not any(i["severity"] == "must_fix" for i in result["issues"])
        and not any(b["overrun"] > 0 for b in result["beats"])
    )
    (cwd / "probe.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
