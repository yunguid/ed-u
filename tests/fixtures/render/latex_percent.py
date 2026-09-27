from edscene import *


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            self.play(Write(tex(r"P(A) = 50% \text{ of the time}")), run_time=0.5 * d)
