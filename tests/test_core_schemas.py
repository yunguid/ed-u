import json
import re
from pathlib import Path

import pytest

from edu.schemas import Beat, Option, sentence_length_stats, validate_plan

FIXTURES = Path(__file__).parent / "fixtures" / "narration"
EXAMPLES = Path(__file__).parents[1] / "docs" / "v2" / "teachers" / "examples"


def test_sample_plan_is_valid(plan):
    assert validate_plan(plan) == []


def mutate_duplicate_beat(plan):
    plan.scenes[1].beats.append(plan.scenes[0].beats[0].model_copy())


def mutate_duplicate_checkpoint(plan):
    plan.checkpoints[2].id = "c1"


def mutate_duplicate_criterion(plan):
    plan.final_question.criteria.append(plan.final_question.criteria[0].model_copy())


def mutate_after_beat(plan):
    plan.checkpoints[1].after_beat = "s9b9"


def mutate_rewatch_scene(plan):
    plan.checkpoints[1].rewatch_scene = "s7"


def mutate_two_options(plan):
    plan.checkpoints[1].options.pop()


def mutate_two_correct(plan):
    plan.checkpoints[1].options[1].correct = True


def mutate_none_correct(plan):
    plan.checkpoints[1].options[0].correct = False


def mutate_one_scene(plan):
    plan.scenes.pop()
    plan.checkpoints = [c for c in plan.checkpoints if c.after_beat.startswith("s1")]


def mutate_long_option(plan):
    plan.checkpoints[1].options[0] = Option(text="a much longer option text", correct=True, feedback="f")


def mutate_short_beat(plan):
    plan.scenes[0].beats[0].sentences = ["The pan is hot and ready now."]  # 7 words


def mutate_long_beat(plan):
    plan.scenes[0].beats[0].sentences = [" ".join(["word"] * 30) + ".", " ".join(["word"] * 31) + "."]


def mutate_no_sentences(plan):
    plan.scenes[0].beats[0].sentences = []


def mutate_two_sentences_in_one(plan):
    plan.scenes[0].beats[0].sentences = ["The pan is hot. The steak starts to sizzle."]


def mutate_empty_sentence(plan):
    plan.scenes[0].beats[0].sentences = ["The pan is hot, and the steak is waiting.", "  "]


def mutate_41_words(plan):
    plan.scenes[0].beats[0].sentences = [" ".join(["word"] * 41) + "."]


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (mutate_duplicate_beat, "duplicate beat ids: s1b1"),
        (mutate_duplicate_checkpoint, "duplicate checkpoint ids: c1"),
        (mutate_duplicate_criterion, "duplicate criterion ids: k1"),
        (mutate_after_beat, "checkpoint c1: after_beat 's9b9' is not a beat id"),
        (mutate_rewatch_scene, "checkpoint c1: rewatch_scene 's7' is not a scene id"),
        (mutate_two_options, "checkpoint c1: has 2 options; exactly 3 are required"),
        (mutate_two_correct, "checkpoint c1: has 2 correct options; exactly 1 is required"),
        (mutate_none_correct, "checkpoint c1: has 0 correct options; exactly 1 is required"),
        (mutate_one_scene, "the plan has 1 scene(s); at least 2 are required"),
        (mutate_long_option, "checkpoint c1: longest option is 3.1x the shortest"),
        (mutate_short_beat, "beat s1b1 has 7 words; use 8 to 60"),
        (mutate_long_beat, "beat s1b1 has 61 words; use 8 to 60"),
        (mutate_no_sentences, "beat s1b1 has 0 words; use 8 to 60"),
        (mutate_two_sentences_in_one, "beat s1b1 sentence 1 holds more than one sentence"),
        (mutate_empty_sentence, "beat s1b1 sentence 2 is empty"),
        (mutate_41_words, "beat s1b1 sentence 1 has 41 words (max 40 for one TTS take)"),
    ],
)
def test_validate_plan_reports_each_structural_problem(plan, mutate, expected):
    mutate(plan)
    problems = validate_plan(plan)
    assert len(problems) == 1, problems
    assert problems[0].startswith(expected)


def test_option_length_ratio_boundary_is_two(plan):
    options = plan.checkpoints[1].options
    options[0].text, options[1].text, options[2].text = "x" * 16, "y" * 8, "z" * 10
    assert validate_plan(plan) == []
    options[0].text = "x" * 17
    assert validate_plan(plan) == [
        "checkpoint c1: longest option is 2.1x the shortest (max 2.0); make the options similar in length"
    ]


def test_sentence_and_beat_limits_are_inclusive_and_numbers_are_not_sentence_breaks(plan):
    s1b1, s1b2, s2b1, _ = [b for s in plan.scenes for b in s.beats]
    s1b1.sentences = [
        " ".join(["word"] * 39) + " end.",  # 40 words
        "The deal cost $1.5 million in 2026.",
    ]
    s1b2.sentences = ["One two three four five six seven eight."]  # 8 words
    # 60 words; the 170-character sentence is fine, captions split it into cues
    s2b1.sentences = [" ".join(["longer"] * 24) + ".", " ".join(["word"] * 36) + "."]
    assert validate_plan(plan) == []
    assert s1b1.narration == " ".join(s1b1.sentences)


def _examples() -> list[str]:
    """The sentences of the passages written to the voice guide (docs/v2/teachers/examples)."""
    text = " ".join(p.read_text() for p in sorted(EXAMPLES.glob("*.txt")))
    return [s for s in re.split(r"(?<=[.?!])\s+(?=[A-Z])", " ".join(text.split())) if s]


def _with_beats(plan, scenes: list[list[list[str]]]):
    """The plan with its scenes' beats replaced by these sentences (checkpoints point at s1b1..s2b2)."""
    for scene, beats in zip(plan.scenes, scenes, strict=True):
        scene.beats = [Beat(id=f"{scene.id}b{i}", sentences=s, diagram="math", visual="v")
                       for i, s in enumerate(beats, 1)]
    return plan


@pytest.mark.parametrize("lesson", sorted(json.loads((FIXTURES / "staccato_plans.json").read_text())))
def test_the_staccato_plans_the_voice_guide_replaces_fail_the_variety_check(plan, lesson):
    """Every beat's sentences from the nine plans in data/lessons before the voice guide (snapshot in the fixture)."""
    scenes = json.loads((FIXTURES / "staccato_plans.json").read_text())[lesson]
    plan = _with_beats(plan, [scenes[0], [b for s in scenes[1:] for b in s]])
    problems = validate_plan(plan)
    assert [p.split(" (")[0] for p in problems] == ["sentence lengths barely vary", "almost no sentence is long"]


def test_the_voice_guide_examples_pass_the_variety_check(plan):
    sentences = _examples()
    sd, p90 = sentence_length_stats(sentences)
    assert len(sentences) >= 25 and sd >= 6 and p90 >= 20, (len(sentences), sd, p90)
    beats, words = [[]], 0
    for s in sentences:  # greedy beats of at most 60 words
        if words + len(s.split()) > 60:
            beats.append([])
            words = 0
        beats[-1].append(s)
        words += len(s.split())
    half = len(beats) // 2
    assert validate_plan(_with_beats(plan, [beats[:half], beats[half:]])) == []


@pytest.mark.parametrize("n, judged", [(24, False), (25, True)])
def test_a_short_lesson_is_not_judged_on_variety(plan, n, judged):
    sentences = ["Every sentence here has exactly nine words in it."] * n
    beats = [sentences[i:i + 6] for i in range(0, n, 6)]  # 54 words a beat
    plan = _with_beats(plan, [beats[:2], beats[2:]])
    assert [p.split(" (")[0] for p in validate_plan(plan)] == (
        ["sentence lengths barely vary", "almost no sentence is long"] if judged else []
    )


@pytest.mark.parametrize("sentence, two", [
    ("The U.S. Treasury sells these bonds.", False),
    ("Picture Dr. Lee opening her bakery.", False),
    ("Mr. Smith owns three shops.", False),
    ("The St. Louis Fed tracks this rate.", False),
    ("Take a country, e.g. France, as the case.", False),
    ("Fees, taxes, etc. Then the profit is taxed.", True),
    ("Does the price rise? No. It falls.", True),
    ("She said “stop.” Then she left.", True),
])
def test_abbreviations_are_not_sentence_breaks(plan, sentence, two):
    plan.scenes[0].beats[0].sentences = [sentence]
    assert any("holds more than one sentence" in p for p in validate_plan(plan)) is two
