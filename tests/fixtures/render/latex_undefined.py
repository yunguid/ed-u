from edscene import *


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            self.play(Write(tex(r"\vecx + \frac{1}{2}")), run_time=0.5 * d)
