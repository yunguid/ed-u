from edscene import *

# the panel turns the next flat color right after each self.sentence(n) returns
COLORS = ["#FF0000", "#00FF00", "#0000FF", "#FFFF00", "#FF00FF"]


class Lesson(EdScene):
    def construct(self):
        panel = Rectangle(width=6, height=4, fill_color="#808080", fill_opacity=1, stroke_width=0)
        self.add(panel)
        with self.beat("s1b1") as d:
            for n in (1, 2):
                s = self.sentence(n)
                panel.set_fill(COLORS[n - 1])
                self.wait(0.5 * s)
        with self.beat("s1b2") as d:
            for n in (1, 2, 3):
                s = self.sentence(n)
                panel.set_fill(COLORS[n + 1])
                self.wait(0.5 * s)
