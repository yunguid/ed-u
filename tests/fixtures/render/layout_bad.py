from edscene import *


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            title = Text("The derivative measures the instantaneous rate of change of a function", font_size=48)
            title.to_edge(UP)
            eq = MathTex(r"f'(x) = \lim_{h \to 0} \frac{f(x+h) - f(x)}{h}")
            note = Text("slope of the secant line", font_size=32).move_to(0.2 * DOWN)
            self.play(Write(title), run_time=0.3 * d)
            self.play(Write(eq), FadeIn(note), run_time=0.3 * d)
        with self.beat("s1b2") as d:
            axes = Axes(x_range=[-3, 3], y_range=[-1, 9], x_length=6, y_length=4)
            self.play(Create(axes), run_time=0.5 * d)
        with self.beat("s1b3") as d:
            self.play(Rotate(Square(side_length=0.5).to_corner(DR, buff=0.6)), run_time=d + 1.0)
