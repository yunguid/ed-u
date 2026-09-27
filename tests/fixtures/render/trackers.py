import numpy as np

from edscene import *


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            axes = to_region(Axes(x_range=[0, 4], y_range=[0, 16], x_length=6, y_length=4), "left")
            graph = axes.plot(lambda x: x**2, color=BLUE)
            x = ValueTracker(1)
            dot = always_redraw(lambda: Dot(axes.c2p(x.get_value(), x.get_value() ** 2), color=YELLOW))
            readout = always_redraw(lambda: DecimalNumber(x.get_value(), num_decimal_places=2).to_edge(UR, buff=0.8))
            self.play(Create(axes), Create(graph), FadeIn(dot), FadeIn(readout), run_time=0.3 * d)
            self.play(x.animate.set_value(3), run_time=0.4 * d)
        with self.beat("s1b2") as d:
            pixels = np.uint8(np.linspace(0, 255, 64 * 64 * 3).reshape(64, 64, 3))
            picture = ImageMobject(pixels).scale_to_fit_height(1.5)
            to_region(picture, "right")
            cloud = PointCloudDot(radius=0.4, color=TEAL).next_to(picture, DOWN, buff=0.4)
            self.play(FadeIn(picture), FadeIn(cloud), x.animate.set_value(2), run_time=0.5 * d)
