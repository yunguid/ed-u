"""House base for lesson scenes. `from edscene import *` gives all of ManimCE 0.21 (including `np`), the `math`
module, and the names below.

Frame: 14.22 x 8 units, origin at the center, black background (BG). Text uses CMU Serif; MathTex/Tex use
a template with amsmath, amssymb, mathtools, bm and cancel.

Colors (manim constants; one color per symbol for the whole lesson, from the plan's color roles):
  BG = "#000000"                       frame background, also the player's stage color
  PALETTE                              {"BLUE", "YELLOW", "GREEN", "RED", "GOLD", "TEAL", "PURPLE"} -> color
  TEXT = WHITE, DIM = GREY_B           prose, and de-emphasized text
  HIGHLIGHT = YELLOW                   what the narration points at (Indicate, SurroundingRectangle)
  GOOD = GREEN, BAD = RED              correct / wrong

Layout (never use raw coordinates; place with these, next_to, arrange, align_to):
  SAFE = 0.5                           margin inside the frame edge that nothing may cross
  SAFE_WIDTH = 13.22, SAFE_HEIGHT = 7  the usable area
  to_region(m, name) -> m              scale m down (never up) to fit the region, then center it there:
      "top"     y 2.4..3.5, full width   title band
      "center"  y -2.2..2.2, full width  main stage
      "left" / "right"                   halves of "center"
      "bottom"  y -3.5..-2.4             caption band
  fit_width(m, w=SAFE_WIDTH) -> m      scale m down (never up) so m.width <= w
  title_text(s, **kw) -> Text          40 pt, fitted, already placed in "top"
  body_text(s, font_size=32, width=SAFE_WIDTH, **kw) -> Text
                                       prose or a label; shrinks to fit width ("\\n" breaks lines)
  tex(*parts, **kw) -> MathTex         math only, raw strings, no $ or unicode; escape % as \\%;
                                       parts split for TransformMatchingTex/coloring; shrinks to SAFE_WIDTH

class <SceneName>(EdScene) -- the only class in the file; write construct() (helper methods are fine):
  with self.beat("s1b2") as d:         d = that beat's narration length in seconds. Its audio starts at the
      ...                              `with`; animate inside, run_times summing to at most d (write them as
                                       fractions of d). On exit the scene waits out the rest of the narration.
  Beats must be entered in beats.json order, each exactly once, never nested (else BeatOrderError); the id is
  a string literal.
  self.clear_stage(*keep, run_time=0.5)  FadeOut every object on screen except keep

Checked before running: imports only `from edscene import *`, `import numpy as np`, `import math`; no
config/utils/os/sys, no open/eval/exec/getattr, no dunders, no file I/O; do not override setup, tear_down,
render, play, wait, beat, add_sound or clear_stage.
"""

import json as _json
import math
from contextlib import contextmanager as _contextmanager
from glob import glob as _glob
from pathlib import Path as _Path

import manim as _manim
import manimpango as _manimpango
from manim import *  # noqa: F403

BG = "#000000"
PALETTE = {"BLUE": BLUE, "YELLOW": YELLOW, "GREEN": GREEN, "RED": RED, "GOLD": GOLD, "TEAL": TEAL, "PURPLE": PURPLE}
TEXT = WHITE
DIM = GREY_B
HIGHLIGHT = YELLOW
GOOD = GREEN
BAD = RED

SAFE = 0.5
SAFE_WIDTH = round(config.frame_width - 2 * SAFE, 2)
SAFE_HEIGHT = config.frame_height - 2 * SAFE

_X = config.frame_width / 2 - SAFE
_Y = config.frame_height / 2 - SAFE
_GAP = 0.15
REGIONS = {
    "top": (-_X, 2.4, _X, _Y),
    "center": (-_X, -2.2, _X, 2.2),
    "left": (-_X, -2.2, -_GAP, 2.2),
    "right": (_GAP, -2.2, _X, 2.2),
    "bottom": (-_X, -_Y, _X, -2.4),
}

_CMU_DIR = "/usr/local/texlive/*/texmf-dist/fonts/opentype/public/cm-unicode"
_CMU_FILES = ("cmunrm.otf", "cmunbx.otf", "cmunti.otf", "cmunbi.otf")
FONT = "CMU Serif"


def _register_cmu() -> None:
    dirs = sorted(_glob(_CMU_DIR))
    if not dirs:
        raise FileNotFoundError(f"CMU Serif not found under {_CMU_DIR} (it ships with MacTeX)")
    for name in _CMU_FILES:
        _manimpango.register_font(str(_Path(dirs[-1]) / name))


_register_cmu()
config.background_color = BG
TEX_TEMPLATE = TexTemplate()
TEX_TEMPLATE.add_to_preamble(r"\usepackage{mathtools}" "\n" r"\usepackage{bm}" "\n" r"\usepackage{cancel}")
config.tex_template = TEX_TEMPLATE
for _cls in (Text, MarkupText, Paragraph):
    _cls.set_default(font=FONT)


def fit_width(m, w=SAFE_WIDTH):
    """Scale m down (never up) so its width is at most w; returns m."""
    if m.width > w:
        m.scale_to_fit_width(w)
    return m


def to_region(m, name):
    """Scale m down (never up) to fit region `name` and center it there; returns m."""
    if name not in REGIONS:
        raise ValueError(f"unknown region {name!r}; use one of {', '.join(REGIONS)}")
    x0, y0, x1, y1 = REGIONS[name]
    factors = [1.0]
    if m.width > 0:
        factors.append((x1 - x0) / m.width)
    if m.height > 0:
        factors.append((y1 - y0) / m.height)
    if min(factors) < 1:
        m.scale(min(factors))
    return m.move_to([(x0 + x1) / 2, (y0 + y1) / 2, 0])


def title_text(s, **kw):
    """A 40 pt title, fitted to the safe width and placed in the "top" region."""
    kw.setdefault("font_size", 40)
    return to_region(Text(s, **kw), "top")


def body_text(s, font_size=32, width=SAFE_WIDTH, **kw):
    """Prose or a label at font_size (28-32 for labels); shrinks to fit `width`."""
    return fit_width(Text(s, font_size=font_size, **kw), width)


def tex(*parts, **kw):
    """MathTex with the house template; shrinks to the safe width."""
    kw.setdefault("tex_template", TEX_TEMPLATE)
    return fit_width(MathTex(*parts, **kw))


class BeatOrderError(Exception):
    """A beat was used out of beats.json order, twice, nested, unknown, never used, or its audio is missing."""


class EdScene(Scene):
    """Scene with narration beats read from ./beats.json; writes ./timings.json when rendered."""

    beat_log: list

    def _beats(self) -> list:
        if not hasattr(self, "_beat_list"):
            spec = _json.loads(_Path("beats.json").read_text())
            self._beat_list = spec["beats"]
            self._next_beat = 0
            self._open_beat = None
            self.beat_log = []
        return self._beat_list

    @_contextmanager
    def beat(self, beat_id):
        """Play beat_id's narration from now; yields its duration d and holds the beat until the audio ends."""
        beats = self._beats()
        if self._open_beat is not None:
            raise BeatOrderError(f"beat {beat_id!r} was opened inside beat {self._open_beat!r}; beats cannot nest")
        order = [b["id"] for b in beats]
        if self._next_beat >= len(beats) or order[self._next_beat] != beat_id:
            expected = order[self._next_beat] if self._next_beat < len(beats) else "no more beats"
            raise BeatOrderError(
                f"beat {beat_id!r} used out of order: expected {expected!r}; beats.json order is {order}"
            )
        spec = beats[self._next_beat]
        audio = _Path(spec["audio"])
        if not audio.is_absolute():
            audio = _Path.cwd() / audio
        if not audio.is_file():
            raise BeatOrderError(f"beat {beat_id!r}: audio file {audio} does not exist")
        d = float(spec["duration"])
        self._next_beat += 1
        self._open_beat = beat_id
        start = self.time
        self.add_sound(str(audio))
        yield d
        body = self.time - start
        frames = math.ceil((d - body) * config.frame_rate - 1e-6)
        if frames > 0:
            moving = self.always_update_mobjects or self.updaters or any(
                m.has_time_based_updater() for m in self.get_mobject_family_members()
            )
            # a frozen wait renders int(t*fps) frames, an animated one len(arange(0, t, 1/fps)); both give `frames`
            padding = max(frames - 0.5, 1) if moving else frames + 0.5
            self.wait(padding / config.frame_rate, frozen_frame=not moving)
        self._open_beat = None
        self.beat_log.append({"id": beat_id, "start": start, "end": self.time, "audio": d, "body": body})

    def clear_stage(self, *keep, run_time=0.5):
        """FadeOut every object on screen except `keep` (and groups that contain one of them)."""
        kept = {id(k) for k in keep}
        gone = [m for m in self.mobjects if not any(id(f) in kept for f in m.get_family())]
        if gone:
            self.play(*(FadeOut(m) for m in gone), run_time=run_time)

    def tear_down(self):
        beats = self._beats()
        if self._next_beat != len(beats):
            unused = [b["id"] for b in beats[self._next_beat :]]
            raise BeatOrderError(f"beats never used: {unused}; every beat in beats.json must be used once, in order")
        if not config.dry_run:
            timings = {
                "beats": [{"id": b["id"], "start": round(b["start"], 6), "end": round(b["end"], 6)} for b in self.beat_log],
                "duration": round(self.time, 6),
            }
            _Path("timings.json").write_text(_json.dumps(timings, indent=1))


__all__ = [n for n in dir(_manim) if not n.startswith("_")] + [
    "math", "BG", "PALETTE", "TEXT", "DIM", "HIGHLIGHT", "GOOD", "BAD", "FONT", "TEX_TEMPLATE",
    "SAFE", "SAFE_WIDTH", "SAFE_HEIGHT", "REGIONS",
    "fit_width", "to_region", "title_text", "body_text", "tex", "BeatOrderError", "EdScene",
]
