from edscene import *


class Lesson(EdScene):
    def construct(self):
        for beat_id in ["s1b2", "s1b1"]:
            with self.beat(beat_id) as d:
                self.play(Create(Circle()), run_time=0.5 * d)
