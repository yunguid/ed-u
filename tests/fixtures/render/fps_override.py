from edscene import *

config.frame_rate = 24


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            self.play(Create(Circle()), run_time=0.5 * d)
