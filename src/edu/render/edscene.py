"""House base for lesson scenes. `from edscene import *` gives all of ManimCE 0.21 (including `np`), the `math`
module, and the names below.

Frame: 14.22 x 8 units, origin at the center, black background (BG). Text uses CMU Serif; MathTex/Tex use
a template with amsmath, amssymb, mathtools, bm and cancel.

Colors (manim constants; one color per symbol for the whole lesson, from the plan's color roles):
  BG = "#000000"                       frame background, also the player's stage color
  PALETTE                              {"BLUE", "YELLOW", "GREEN", "RED", "GOLD", "ORANGE", "TEAL", "PURPLE"}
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
  with self.beat("s1b2") as d:         d = that beat's narration length in seconds, including the pause after
      s = self.sentence(1)             its last sentence. Its audio starts at the `with`. On exit the scene waits
      self.play(..., run_time=0.6 * s)   out the rest of the narration.
      s = self.sentence(2)             self.sentence(n): wait until sentence n (1-based) of this beat starts being
      self.play(..., run_time=0.5 * s)   spoken, and return the seconds until the next sentence starts (or the
                                       beat ends). Call it for each sentence in order; animate that sentence
                                       with run_times summing to at most 0.85 * s.
  Beats must be entered in beats.json order, each exactly once, never nested (else BeatOrderError); the id is
  a string literal. Sentence numbers only go up within a beat.
  self.clear_stage(*keep, run_time=0.5)  FadeOut every object on screen except keep

Diagram kit (each returns a VGroup at the origin; place it with to_region/next_to; parts are attributes, so
animate them one by one: FadeIn(f.steps[0]), GrowArrow(f.arrows[0]), GrowFromEdge(w.bars[1], DOWN), ...):
  label_box(s, color=TEXT, font_size=28, width=None) -> VGroup .box .label
                                       rounded box around a short label (a stage, a party, a part)
  flow(labels, direction=RIGHT, color=GREY_B, font_size=28) -> VGroup .steps [label_box] .arrows [Arrow]
                                       stages joined by arrows, left to right (or DOWN), fitted to the width
  timeline(marks, start, end, length=11, color=GREY_B) -> VGroup .line .ticks .dates .labels
      marks = [(value, date_label, event_label)]; value positions the mark between start and end; dates sit
      under the ticks, event labels above at two alternating heights
  stack_bar(parts, height=4, width=1.6, fmt="{:g}") -> VGroup .segments .names .values
      parts = [(name, value, color)] bottom to top; one bar whose segment heights are proportional to value,
      name and value to the right of each segment (fmt formats the value, e.g. "${:g}M"). To compare stacks,
      give each a height proportional to its total and place them as one group (to_region on the group), so
      they keep one scale
  waterfall(steps, height=4, bar_width=1.1, fmt="{:g}", end_label="End", colors=(BLUE, GREEN, RED, BLUE))
      -> VGroup .bars .values .names .links
      steps = [(name, value)]: the first is the starting total, the rest are changes (+ up, - down); an end bar
      with the final total is added. fmt formats magnitudes ("${:g}M"); changes get a + or - in front, a
      negative total a -. Totals may go below zero (a loss): bars then hang below the zero line and the names
      sit under the lowest bar. colors = (start, increase, decrease, end). Names longer than a bar wrap.
  bars(values, names, colors, height=4, bar_width=0.9, fmt="{:g}", max_value=None) -> VGroup .bars .values
      .names .base                     simple vertical bar chart on a baseline (.base, the zero line), values
                                       above the bars; a negative value hangs below the baseline with its value
                                       under it (fmt formats magnitudes; negatives get a -)
  table(rows, header=None, font_size=28, color=GREY_B) -> VGroup .cells[r][c] .rows[r] .grid
      rows = [[str]]; at most 4 rows and 3 columns of 1-3 words; header row (if any) is .rows[0], bold
  arrow_label(arrow, s, color=TEXT, font_size=28, side=LEFT) -> Text
                                       a label beside the middle of an arrow, clear of it (amounts on money arrows)
  callout(label, point, direction=UR, length=1.0, color=TEXT, font_size=28) -> VGroup .line .label
                                       a leader line from point to a label, for naming the parts of a schematic

Checked before running: imports only `from edscene import *`, `import numpy as np`, `import math`; no
config/utils/os/sys, no open/eval/exec/getattr, no dunders, no file I/O; do not override setup, tear_down,
render, play, wait, beat, sentence, add_sound or clear_stage.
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
PALETTE = {
    "BLUE": BLUE, "YELLOW": YELLOW, "GREEN": GREEN, "RED": RED, "GOLD": GOLD, "ORANGE": ORANGE, "TEAL": TEAL,
    "PURPLE": PURPLE,
}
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


def label_box(s, color=TEXT, font_size=28, width=None):
    """A short label inside a rounded box; .box and .label."""
    label = Text(s, font_size=font_size, color=color)
    if width is not None:
        fit_width(label, width - 0.4)
    box = RoundedRectangle(
        corner_radius=0.15, width=max(label.width + 0.5, width or 0), height=label.height + 0.45,
        stroke_color=color, stroke_width=3,
    )
    group = VGroup(box, label.move_to(box))
    group.box, group.label = box, label
    return group


def flow(labels, direction=RIGHT, color=GREY_B, font_size=28):
    """Stages joined by arrows along `direction` (RIGHT or DOWN); .steps and .arrows. Fitted to the safe area."""
    steps = [label_box(s, font_size=font_size) for s in labels]
    if np.allclose(direction, RIGHT):
        width = max(s.width for s in steps)
        steps = [label_box(s, font_size=font_size, width=width) for s in labels]
    row = VGroup(*steps).arrange(direction, buff=0.9)
    arrows = [
        Arrow(a.get_edge_center(direction), b.get_edge_center(-direction), buff=0.12, color=color, stroke_width=4,
              max_tip_length_to_length_ratio=0.35)
        for a, b in zip(steps, steps[1:])
    ]
    group = VGroup(row, *arrows)
    group.steps, group.arrows = steps, arrows
    fit_width(group)
    if group.height > SAFE_HEIGHT - 2.4:
        group.scale_to_fit_height(SAFE_HEIGHT - 2.4)
    return group.move_to(ORIGIN)


def timeline(marks, start, end, length=11, color=GREY_B):
    """A horizontal time line; marks = [(value, date_label, event_label)]; .line .ticks .dates .labels.
    Dates sit under their ticks; event labels sit above, alternating between two heights."""
    line = Line(length / 2 * LEFT, length / 2 * RIGHT, color=color, stroke_width=4)
    ticks, dates, labels = [], [], []
    for i, (value, date, event) in enumerate(marks):
        x = -length / 2 + length * (value - start) / (end - start)
        tick = Line(0.15 * DOWN, 0.15 * UP, color=color, stroke_width=4).move_to([x, 0, 0])
        d = Text(str(date), font_size=26, color=DIM).next_to(tick, DOWN, buff=0.2)
        e = Text(event, font_size=28).next_to(tick, UP, buff=0.3 + 0.6 * (i % 2))
        stem = Line(tick.get_top(), [x, e.get_bottom()[1] - 0.08, 0], color=DIM, stroke_width=2)
        ticks.append(VGroup(tick, stem)), dates.append(d), labels.append(e)
    group = VGroup(line, *ticks, *dates, *labels)
    group.line, group.ticks, group.dates, group.labels = line, ticks, dates, labels
    fit_width(group)
    return group.move_to(ORIGIN)


def stack_bar(parts, height=4, width=1.6, fmt="{:g}"):
    """One stacked bar, parts = [(name, value, color)] bottom to top; .segments .names .values."""
    total = sum(v for _, v, _ in parts)
    segments, names, values = [], [], []
    y = -height / 2
    for name, value, color in parts:
        h = height * value / total
        seg = Rectangle(width=width, height=h, fill_color=color, fill_opacity=0.75, stroke_color=color,
                        stroke_width=2).move_to([0, y + h / 2, 0])
        y += h
        v = Text(fmt.format(value), font_size=28, color=color).next_to(seg, RIGHT, buff=0.25)
        n = Text(name, font_size=28).next_to(v, RIGHT, buff=0.2)
        segments.append(seg), values.append(v), names.append(n)
    group = VGroup(*segments, *values, *names)
    group.segments, group.names, group.values = segments, names, values
    return group.move_to(ORIGIN)


def _wrapped(s, width, font_size):
    """Text of s at font_size, broken onto two lines if it is wider than width, then fitted to width."""
    text = Text(s, font_size=font_size)
    words = s.split()
    if text.width > width and len(words) > 1:
        cut = min(range(1, len(words)), key=lambda k: abs(len(" ".join(words[:k])) - len(" ".join(words[k:]))))
        text = Text(" ".join(words[:cut]) + "\n" + " ".join(words[cut:]), font_size=font_size, line_spacing=0.8)
    return fit_width(text, width)


def waterfall(steps, height=4, bar_width=1.1, fmt="{:g}", end_label="End", colors=(BLUE, GREEN, RED, BLUE)):
    """steps = [(name, value)]: a start total then changes; adds an end bar. .bars .values .names .links.
    fmt formats magnitudes ("${:g}M"); changes get a leading + or -. Totals below zero hang from the zero line."""
    running = [steps[0][1]]
    for _, v in steps[1:]:
        running.append(running[-1] + v)
    low = min(*running, 0)
    unit = height / ((max(*running, 0) - low) or 1)
    gap = 0.55
    bars, values, links = [], [], []
    items = [*steps, (end_label, running[-1])]
    for i, (name, value) in enumerate(items):
        x = i * (bar_width + gap)
        if i == 0 or i == len(items) - 1:
            lo, hi = sorted((0, value))
            color = colors[0 if i == 0 else 3]
            text = ("-" if value < 0 else "") + fmt.format(abs(value))
        else:
            lo, hi = sorted((running[i - 1], running[i]))
            color = colors[1] if value >= 0 else colors[2]
            text = ("+" if value >= 0 else "-") + fmt.format(abs(value))
        bar = Rectangle(width=bar_width, height=max((hi - lo) * unit, 0.02), fill_color=color, fill_opacity=0.8,
                        stroke_color=color, stroke_width=2).move_to([x, (lo + hi) / 2 * unit, 0])
        v = Text(text, font_size=26, color=color).next_to(bar, UP, buff=0.15)
        bars.append(bar), values.append(v)
        if i > 0:
            y = running[i - 1] * unit
            links.append(DashedLine([bars[i - 1].get_right()[0], y, 0], [bar.get_left()[0], y, 0], color=DIM,
                                    stroke_width=2, dash_length=0.08))
    floor = min(b.get_bottom()[1] for b in bars)
    names = [_wrapped(name, bar_width + gap - 0.1, 24).next_to([b.get_x(), floor, 0], DOWN, buff=0.2)
             for (name, _), b in zip(items, bars)]
    group = VGroup(*bars, *values, *names, *links)
    group.bars, group.values, group.names, group.links = bars, values, names, links
    fit_width(group)
    return group.move_to(ORIGIN)


def bars(values, names, colors, height=4, bar_width=0.9, fmt="{:g}", max_value=None):
    """Vertical bars on a baseline (the zero line); a negative value hangs below it. .bars .values .names .base."""
    low = min(*values, 0)
    unit = height / (((max_value or max(*values, 0)) - low) or 1)
    gap = 0.6
    base = Line(LEFT * 0.3, RIGHT * (len(values) * (bar_width + gap) - gap + 0.3), color=DIM, stroke_width=3)
    bar_list, value_list = [], []
    for i, (value, color) in enumerate(zip(values, colors)):
        h = max(abs(value) * unit, 0.02)
        bar = Rectangle(width=bar_width, height=h, fill_color=color, fill_opacity=0.8, stroke_color=color,
                        stroke_width=2)
        bar.move_to([i * (bar_width + gap) + bar_width / 2, h / 2 if value >= 0 else -h / 2, 0])
        v = Text(("-" if value < 0 else "") + fmt.format(abs(value)), font_size=26, color=color)
        v.next_to(bar, UP if value >= 0 else DOWN, buff=0.15)
        bar_list.append(bar), value_list.append(v)
    floor = min(m.get_bottom()[1] for m in [base, *bar_list, *value_list])
    name_list = [_wrapped(name, bar_width + gap - 0.1, 24).next_to([b.get_x(), floor, 0], DOWN, buff=0.2)
                 for name, b in zip(names, bar_list)]
    group = VGroup(base, *bar_list, *value_list, *name_list)
    group.bars, group.values, group.names, group.base = bar_list, value_list, name_list, base
    fit_width(group)
    return group.move_to(ORIGIN)


def table(rows, header=None, font_size=28, color=GREY_B):
    """A grid of short text cells; .cells[r][c], .rows[r] (header is rows[0]), .grid."""
    all_rows = ([header] if header else []) + [list(r) for r in rows]
    cells = [
        [Text(str(c), font_size=font_size, weight=BOLD if header and r == 0 else NORMAL) for c in row]
        for r, row in enumerate(all_rows)
    ]
    n_cols = max(len(r) for r in cells)
    col_w = [max(row[c].width for row in cells if c < len(row)) + 0.6 for c in range(n_cols)]
    row_h = max(cell.height for row in cells for cell in row) + 0.45
    width, height = sum(col_w), row_h * len(cells)
    x_edges = np.cumsum([0, *col_w]) - width / 2
    for r, row in enumerate(cells):
        for c, cell in enumerate(row):
            cell.move_to([(x_edges[c] + x_edges[c + 1]) / 2, height / 2 - (r + 0.5) * row_h, 0])
    lines = [Line([-width / 2, height / 2 - r * row_h, 0], [width / 2, height / 2 - r * row_h, 0], color=color,
                  stroke_width=2) for r in range(1, len(cells))]
    lines += [Line([x, height / 2, 0], [x, -height / 2, 0], color=color, stroke_width=2) for x in x_edges[1:-1]]
    grid = VGroup(*lines)
    row_groups = [VGroup(*row) for row in cells]
    group = VGroup(grid, *row_groups)
    group.cells, group.rows, group.grid = cells, row_groups, grid
    fit_width(group)
    return group.move_to(ORIGIN)


def arrow_label(arrow, s, color=TEXT, font_size=28, side=LEFT):
    """Text beside the middle of `arrow`, clear of it: on the arrow's left (side=LEFT, seen along its direction)
    or right (side=RIGHT). Use it for the amount on a money arrow."""
    start, end = arrow.get_start(), arrow.get_end()
    along = (end - start) / (np.linalg.norm(end - start) or 1)
    normal = np.array([-along[1], along[0], 0]) * (1 if np.allclose(side, LEFT) else -1)
    text = Text(s, font_size=font_size, color=color)
    reach = abs(normal[0]) * text.width / 2 + abs(normal[1]) * text.height / 2
    return text.move_to(arrow.get_center() + normal * (reach + 0.22))


def callout(label, point, direction=UR, length=1.0, color=TEXT, font_size=28):
    """A leader line from `point` out along `direction` to a text label; .line .label."""
    point = np.array(point, dtype=float)
    unit_dir = np.array(direction, dtype=float) / np.linalg.norm(direction)
    end = point + length * unit_dir
    line = Line(point, end, color=color, stroke_width=2)
    text = Text(label, font_size=font_size, color=color).next_to(end, direction, buff=0.1)
    group = VGroup(line, text)
    group.line, group.label = line, text
    return group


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
        self._beat_start, self._beat_spec, self._sentence = start, spec, 0
        self.add_sound(str(audio))
        yield d
        body = self.time - start
        self._hold(math.ceil((d - body) * config.frame_rate - 1e-6))
        self._open_beat = None
        self.beat_log.append({"id": beat_id, "start": start, "end": self.time, "audio": d, "body": body})

    def _hold(self, frames):
        """Wait exactly `frames` frames (none if frames <= 0)."""
        if frames <= 0:
            return
        moving = self.always_update_mobjects or self.updaters or any(
            m.has_time_based_updater() for m in self.get_mobject_family_members()
        )
        # a frozen wait renders int(t*fps) frames, an animated one len(arange(0, t, 1/fps)); both give `frames`
        padding = max(frames - 0.5, 1) if moving else frames + 0.5
        self.wait(padding / config.frame_rate, frozen_frame=not moving)

    def sentence(self, n):
        """Wait until sentence n (1-based) of the open beat starts; return the seconds until the next sentence
        starts, or until the beat's audio ends for the last sentence."""
        self._beats()
        if self._open_beat is None:
            raise BeatOrderError(f"self.sentence({n}) was called outside a beat")
        spec = self._beat_spec
        starts = [s["start"] for s in spec["sentences"]]
        if not isinstance(n, int) or not 1 <= n <= len(starts):
            raise BeatOrderError(
                f"self.sentence({n!r}) in beat {self._open_beat!r}: this beat has sentences 1 to {len(starts)}"
            )
        if n <= self._sentence:
            raise BeatOrderError(
                f"self.sentence({n}) in beat {self._open_beat!r} came after self.sentence({self._sentence}); "
                "call each sentence once, in increasing order"
            )
        self._sentence = n
        now = self.time - self._beat_start
        # start the sentence's animation on the last frame at or before its first word
        self._hold(math.floor((starts[n - 1] - now) * config.frame_rate + 1e-6))
        now = self.time - self._beat_start
        end = starts[n] if n < len(starts) else float(spec["duration"])
        return max(end - now, 1 / config.frame_rate)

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
    "label_box", "flow", "timeline", "stack_bar", "waterfall", "bars", "table", "arrow_label", "callout",
]
