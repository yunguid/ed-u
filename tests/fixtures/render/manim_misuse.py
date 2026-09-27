from edscene import *


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            c = Circle()
            self.play(c.shift, UP)
