from edscene import *


class Lesson(EdScene):
    def construct(self):
        plane = NumberPlane(background_line_style={"stroke_opacity": 0.3})
        self.add(plane)
        with self.beat("s1b1") as d:
            title = title_text("Patterns the probe must accept")
            axes = to_region(Axes(x_range=[-3, 3], y_range=[-1, 9], x_length=6, y_length=4), "left")
            eq = tex(r"a^2 + b^2 = c^2")
            to_region(eq, "right")
            box = Square(side_length=1.2, color=TEAL).next_to(eq, DOWN, buff=0.5)
            self.play(Write(title), Create(axes), Write(eq), Create(box), run_time=0.8 * d)
        with self.beat("s1b2") as d:
            graph = axes.plot(lambda x: x**2, color=BLUE)
            graph_label = axes.get_graph_label(graph, "x^2", x_val=2)
            brace = Brace(eq, DOWN)
            arrow = Arrow(box.get_left() + LEFT * 1.5, box.get_left(), buff=0.1)
            inside = body_text("A", font_size=36).move_to(box)
            beside = body_text("side", font_size=28).next_to(box, RIGHT, buff=0.2)
            self.play(Create(graph), Write(graph_label), GrowFromCenter(brace), GrowArrow(arrow), run_time=0.5 * d)
            self.play(FadeIn(inside), FadeIn(beside), run_time=0.3 * d)
        with self.beat("s1b3") as d:
            self.play(eq.animate.set_opacity(0.3), run_time=0.3 * d)
            ring = Circle(radius=1.0, color=YELLOW).move_to(eq.get_center())
            self.play(Create(ring), run_time=0.4 * d)
