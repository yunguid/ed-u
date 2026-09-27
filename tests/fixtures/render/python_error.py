from edscene import *


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            self.play(ShowCreation(Circle()), run_time=0.5 * d)
