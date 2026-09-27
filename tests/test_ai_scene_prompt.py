"""The codegen system prompt: its API card is filled in, and its curated examples pass the real checks.

The probe tests run the real sandboxed dry run (about 5 s each)."""

import asyncio
import json
import re
import subprocess

import pytest

from edu import pipeline
from edu.render import runner, static_check

SYSTEM = pipeline.scene_system()


def _examples() -> list[tuple[str, list[tuple[str, float, list[dict]]], str]]:
    """(class name, [(beat id, d, [{start, end}] per sentence)], code) for each example in scene.md; the spec lines
    use the layout of pipeline._brief (tests/test_ai_pipeline.py checks the brief against the same patterns)."""
    section = SYSTEM[SYSTEM.index("# Examples"):]
    specs = re.findall(r"```text\n(.*?)```\s*```python\n(.*?)```", section, re.S)
    out = []
    for spec, code in specs:
        cls = re.search(r"Class name: (\w+)", spec)[1]
        beats = []
        for block in re.split(r"\n(?=s\d+b\d+ )", spec)[1:]:
            beat_id, d, _ = re.match(r"(s\d+b\d+) \(d = ([\d.]+) s, diagram: (\w+)\)$", block, re.M).groups()
            spoken = re.findall(r"^  sentence \d+ \[([\d.]+) to ([\d.]+) s\]: ", block, re.M)
            beats.append((beat_id, float(d), [{"start": float(a), "end": float(b)} for a, b in spoken]))
        out.append((cls, beats, code))
    return out


def test_api_card_is_pasted_in():
    assert "<<" not in SYSTEM
    assert "to_region(m, name)" in SYSTEM and "with self.beat(" in SYSTEM and "self.sentence(1)" in SYSTEM


def test_examples_pass_the_static_check():
    examples = _examples()
    assert len(examples) == 2
    for cls, beats, code in examples:
        assert len(beats) >= 3 and all(sentences for _, _, sentences in beats)
        assert static_check.check(code, cls, [b for b, _, _ in beats]) == []


@pytest.mark.parametrize("index", [0, 1])
def test_examples_probe_clean(index, tmp_path):
    cls, beats, code = _examples()[index]
    scene_dir = tmp_path / "scene"
    scene_dir.mkdir()
    spec = []
    for beat_id, d, sentences in beats:
        wav = tmp_path / f"{beat_id}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=mono:d={d}",
                        "-c:a", "pcm_s16le", str(wav)], check=True)
        spec.append({"id": beat_id, "audio": str(wav), "duration": d, "sentences": sentences})
    (scene_dir / "beats.json").write_text(json.dumps({"fps": 60, "beats": spec}))
    (scene_dir / "scene.py").write_text(code)
    probe = asyncio.run(runner.run_probe(scene_dir, cls))
    assert probe.error is None, probe.error
    assert probe.ok, probe.issues
    assert [b["id"] for b in probe.beats] == [b for b, _, _ in beats]
    assert all(b["overrun"] == 0 for b in probe.beats)
    assert not [i for i in probe.issues if i["severity"] == "must_fix"]
