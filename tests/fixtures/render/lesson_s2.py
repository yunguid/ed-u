from edscene import *


class Lesson(EdScene):
    def construct(self):
        clock = Dot(LEFT * 6, color=GOLD)
        clock.add_updater(lambda m, dt: m.shift(RIGHT * 0.8 * dt))
        self.add(clock)
        with self.beat("s2b1") as d:
            title = title_text("Tangent lines")
            self.play(Write(title), run_time=0.4 * d)
        with self.beat("s2b2") as d:
            line = Line(LEFT * 3, RIGHT * 3, color=TEAL)
            self.play(Create(line), run_time=0.5 * d)
