import pytest
from conftest_render import FIXTURES

from edu.render.static_check import check

BEATS = ["s1b1", "s1b2", "s1b3"]


def scene(body: str, prelude: str = "", header: str = "from edscene import *") -> str:
    lines = "\n".join("        " + line for line in body.strip().splitlines())
    return f"""{header}
{prelude}

class Lesson(EdScene):
    def construct(self):
{lines}
        with self.beat("s1b1") as d:
            self.play(Create(Circle()), run_time=0.5 * d)
        with self.beat("s1b2") as d:
            self.wait(0.5 * d)
        with self.beat("s1b3") as d:
            self.wait(0.5 * d)
"""


def test_fixture_scene_passes():
    assert check((FIXTURES / "lesson_s1.py").read_text(), "Lesson", BEATS) == []


def test_ordinary_code_is_not_rejected():
    body = """
color = BLUE
animation = Create(Square(color=color))
points = [np.array([math.cos(t), math.sin(t), 0]) for t in np.linspace(0, math.tau, 5)]
curve = VMobject().set_points_smoothly(points)
tracker = ValueTracker(0)
label = always_redraw(lambda: DecimalNumber(tracker.get_value()).next_to(curve, UP))
self.add(label)
self.play(animation, rate_func=rate_functions.ease_in_out_sine)
"""
    code = scene(body, prelude="import numpy as np\nimport math").replace(
        "    def construct(self):", "    def arrow_to(self, m):\n        return Arrow(ORIGIN, m.get_center())\n\n    def construct(self):"
    )
    assert check(code, "Lesson", BEATS) == []


@pytest.mark.parametrize(
    ("body", "prelude", "needle"),
    [
        ('utils.commands.run(["/bin/sh", "-c", "id"])', "", "`utils`"),
        ("utils.file_ops.os.remove('/tmp/x')", "", "`utils`"),
        ('getattr(__builtins__, "open")("/etc/passwd")', "", "`getattr`"),
        ('x = __builtins__["exec"]', "", "dunder name `__builtins__`"),
        ("subs = ().__class__.__bases__[0].__subclasses__()", "", "dunder attribute `.__class__`"),
        ('__import__("os").system("id")', "", "`__import__`"),
        ('eval("1 + 1")', "", "`eval`"),
        ('exec("x = 1")', "", "`exec`"),
        ('open("/etc/passwd").read()', "", "`open`"),
        ("vars(self)", "", "`vars`"),
        ("globals()['x'] = 1", "", "`globals`"),
        ("pass", "config.frame_rate = 24", "`config`"),
        ("config.background_color = WHITE", "", "`config`"),
        ('with tempconfig({"frame_rate": 24}):\n    pass', "", "`tempconfig`"),
        ("mobject.svg_mobject.os.system('id')", "", "`os`"),
        ("np.ctypeslib.ctypes.CDLL(None)", "import numpy as np", "`ctypeslib`"),
        ('secret = np.loadtxt("/Users/x/.zshrc", dtype=str)', "import numpy as np", "`loadtxt`"),
        ('np.save("/tmp/out.npy", np.zeros(3))', "import numpy as np", "`save`"),
        ("pass", "import os", "`import os` is not allowed"),
        ("pass", "import numpy", "`import numpy` is not allowed"),
        ("pass", "from manim import utils", "`from manim import utils` is not allowed"),
        ("self.play(ShowCreation(Circle()))", "", "use Create"),
        ("g = Axes().get_graph(lambda x: x)", "", "use axes.plot"),
        ("pass", "CONFIG = {'camera_config': {}}", "`CONFIG`"),
        ("x = TexMobject('a')", "", "use MathTex"),
    ],
)
def test_bypass_attempts_are_rejected(body, prelude, needle):
    problems = check(scene(body, prelude), "Lesson", BEATS)
    assert any(needle in p for p in problems), problems


def test_import_of_edscene_is_required():
    problems = check(scene("pass", header="from manim import *"), "Lesson", BEATS)
    assert any("from edscene import *" in p for p in problems)


def test_extra_classes_and_wrong_bases_are_rejected():
    code = scene("pass") + "\n\nclass Helper(VGroup):\n    pass\n"
    assert any("exactly one class" in p for p in check(code, "Lesson", BEATS))
    assert any("subclass exactly EdScene" in p for p in check(scene("pass").replace("(EdScene)", "(Scene)"), "Lesson", BEATS))
    assert any("define only `class Lesson" in p for p in check(scene("pass").replace("class Lesson", "class Other"), "Lesson", BEATS))


@pytest.mark.parametrize("method", ["tear_down", "sentence"])
def test_overriding_lifecycle_methods_is_rejected(method):
    code = scene("pass").replace("    def construct(self):", f"    def {method}(self, *a):\n        pass\n\n    def construct(self):")
    assert any(f"do not override `{method}`" in p for p in check(code, "Lesson", BEATS))


def test_beat_order_must_match_beats_json_exactly():
    swapped = scene("pass").replace('"s1b1"', '"TMP"').replace('"s1b2"', '"s1b1"').replace('"TMP"', '"s1b2"')
    assert any("must be exactly ['s1b1', 's1b2', 's1b3']" in p for p in check(swapped, "Lesson", BEATS))
    missing = scene("pass").replace('with self.beat("s1b3") as d:', "if True:")
    assert any("used in the order ['s1b1', 's1b2']" in p for p in check(missing, "Lesson", BEATS))
    unknown = check(scene("pass"), "Lesson", ["s1b1", "s1b2"])
    assert any("must be exactly ['s1b1', 's1b2']" in p for p in unknown)


def test_beat_ids_must_be_literals_used_as_context_managers():
    looped = scene('for b in ["s1b1"]:\n    with self.beat(b) as d:\n        pass')
    assert any("single string literal" in p for p in check(looped, "Lesson", BEATS))
    bare = scene('self.beat("s1b1")')
    assert any("only as `with self.beat" in p for p in check(bare, "Lesson", BEATS))


def test_syntax_error_is_reported_with_its_line():
    problems = check("from edscene import *\nclass Lesson(EdScene)\n    pass\n", "Lesson", BEATS)
    assert problems == ["line 2: syntax error: expected ':'"]
