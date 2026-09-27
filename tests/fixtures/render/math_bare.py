from edscene import *


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            dot = Dot(RIGHT * 2 * math.cos(math.pi / 3) + UP * 2 * math.sin(math.pi / 3), color=TEAL)
            self.play(FadeIn(dot), run_time=0.5 * d)
