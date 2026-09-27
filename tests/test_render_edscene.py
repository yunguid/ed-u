"""edscene in process: the value self.sentence(n) returns (generated scenes size their run_times by it), and the chart
helpers with negative values. The scene renders real frames at 64x36 and writes no file."""

import json

import pytest
from conftest_render import make_sentence_wav
from manim import Dot, FadeIn, tempconfig

from edu.render import edscene

FPS = 60
STARTS = [0.05, 1.23, 2.47]  # the beat's sentence starts, none on a frame boundary
DURATION = 3.0


@pytest.fixture(autouse=True)
def isolated_media(tmp_path, monkeypatch):
    """Manim caches Text renders under media_dir (default ./media): keep every test's output in its tmp dir."""
    monkeypatch.chdir(tmp_path)
    with tempconfig({"media_dir": str(tmp_path / "media")}):
        yield


@pytest.fixture
def scene(tmp_path, monkeypatch):
    """A real EdScene in a dir holding a one-beat beats.json (as edu.narration writes it) and the beat's wav."""
    monkeypatch.chdir(tmp_path)
    make_sentence_wav(tmp_path / "s1b1.wav", DURATION, STARTS, 440)
    sentences = [{"start": a, "end": b - 0.1} for a, b in zip(STARTS, [*STARTS[1:], DURATION])]
    (tmp_path / "beats.json").write_text(json.dumps({"fps": FPS, "beats": [
        {"id": "s1b1", "audio": "s1b1.wav", "duration": DURATION, "sentences": sentences}]}))
    with tempconfig({"dry_run": True, "frame_rate": FPS, "pixel_width": 64, "pixel_height": 36,
                     "media_dir": str(tmp_path / "media"), "progress_bar": "none", "verbosity": "ERROR"}):
        yield edscene.EdScene()


def test_sentence_returns_the_time_until_the_next_sentence_starts(scene):
    got = []
    with scene.beat("s1b1"):
        for n, busy in ((1, 0.3), (2, 0.0), (3, 0.2)):
            s = scene.sentence(n)
            got.append((scene.time, s))
            if busy:
                scene.wait(busy)
    # each sentence starts on the last frame at or before its first word ...
    assert [t for t, _ in got] == pytest.approx([3 / FPS, 73 / FPS, 148 / FPS])
    # ... and animations summing to s end exactly when the next one starts (the last one when the beat's audio ends)
    assert [t + s for t, s in got] == pytest.approx([STARTS[1], STARTS[2], DURATION])


def test_after_an_overrun_sentence_returns_one_frame_so_run_times_stay_positive(scene):
    with scene.beat("s1b1"):
        scene.sentence(1)
        scene.wait(2.6)  # sentence 1's animation runs past the first words of sentences 2 and 3
        s = scene.sentence(2)
        assert s == pytest.approx(1 / FPS)
        scene.play(FadeIn(Dot()), run_time=0.5 * s)  # manim raises for a run_time <= 0
        s = scene.sentence(3)
        assert scene.time + s == pytest.approx(DURATION)


def test_bars_hang_negative_values_below_the_baseline_on_one_scale():
    chart = edscene.bars([20, -10, 0], ["gain", "loss", "flat"], [edscene.GREEN, edscene.RED, edscene.BLUE],
                         fmt="${:g}M")
    gain, loss, flat = chart.bars
    zero = chart.base.get_y()
    assert gain.get_bottom()[1] == pytest.approx(zero) and loss.get_top()[1] == pytest.approx(zero)
    assert gain.height == pytest.approx(2 * loss.height) and flat.height < 0.05
    assert [v.text for v in chart.values] == ["$20M", "-$10M", "$0M"]
    assert chart.values[0].get_bottom()[1] > gain.get_top()[1] and chart.values[1].get_top()[1] < loss.get_bottom()[1]
    lowest = min(m.get_bottom()[1] for m in [*chart.bars, *chart.values])
    assert all(n.get_top()[1] < lowest for n in chart.names)
    assert len(edscene.bars([0, 0], ["a", "b"], [edscene.RED, edscene.BLUE]).bars) == 2


def test_waterfall_that_never_rises_above_zero_hangs_from_the_zero_line():
    w = edscene.waterfall([("Start", 0), ("Fees", -10), ("Costs", -5)], fmt="${:g}M")
    start, fees, costs, end = w.bars
    zero = start.get_y()
    assert fees.get_top()[1] == pytest.approx(zero) and end.get_top()[1] == pytest.approx(zero)
    assert costs.get_top()[1] == pytest.approx(fees.get_bottom()[1])
    assert end.get_bottom()[1] == pytest.approx(costs.get_bottom()[1])
    assert fees.height == pytest.approx(2 * costs.height) and end.height == pytest.approx(fees.height + costs.height)
    assert [v.text for v in w.values] == ["$0M", "-$10M", "-$5M", "-$15M"]
    assert all(n.get_top()[1] < end.get_bottom()[1] for n in w.names)
    assert len(edscene.waterfall([("Start", 0), ("Change", 0)]).bars) == 3


def test_waterfall_that_crosses_zero_ends_below_the_start():
    w = edscene.waterfall([("Revenue", 100), ("Costs", -130)], fmt="${:g}M")
    revenue, costs, end = w.bars
    assert end.get_top()[1] == pytest.approx(revenue.get_bottom()[1])
    assert costs.get_top()[1] == pytest.approx(revenue.get_top()[1])
    assert costs.get_bottom()[1] == pytest.approx(end.get_bottom()[1])
    assert 10 * end.height == pytest.approx(3 * revenue.height)
    assert [v.text for v in w.values] == ["$100M", "-$130M", "-$30M"]
    assert all(n.get_top()[1] < end.get_bottom()[1] for n in w.names)
