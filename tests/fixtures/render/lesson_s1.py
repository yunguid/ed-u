from edscene import *


class Lesson(EdScene):
    def construct(self):
        with self.beat("s1b1") as d:
            title = title_text("The derivative")
            eq = tex(r"f'(x) = \lim_{h \to 0} \frac{f(x+h) - f(x)}{h}")
            self.play(Write(title), run_time=0.3 * d)
            self.play(Write(eq), run_time=0.4 * d)
        with self.beat("s1b2") as d:
            note = body_text("the slope of the secant line as h shrinks", font_size=30, color=DIM)
            note.next_to(eq, DOWN, buff=0.4)
            self.play(FadeIn(note), run_time=0.5 * d)
            self.play(Indicate(eq, color=HIGHLIGHT), run_time=0.3 * d)
        with self.beat("s1b3") as d:
            self.clear_stage(title, run_time=0.2 * d)
            axes = to_region(Axes(x_range=[-3, 3], y_range=[-1, 9], x_length=7, y_length=5), "center")
            graph = axes.plot(lambda x: x**2, color=BLUE)
            dot = Dot(axes.c2p(1, 1), color=YELLOW)
            label = tex(r"(1,\ 1)", font_size=32).next_to(dot, RIGHT, buff=0.2)
            self.play(Create(axes), Create(graph), run_time=0.5 * d)
            self.play(FadeIn(dot), Write(label), run_time=0.2 * d)
