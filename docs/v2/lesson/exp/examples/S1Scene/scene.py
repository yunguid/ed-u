from edscene import *


class S1Scene(EdScene):
    def construct(self):
        title = title_text("Where two cells meet")
        p, q = Dot(2.5 * LEFT, radius=0.1, color=BLUE), Dot(2.5 * RIGHT, radius=0.1, color=BLUE)
        p_label = tex("P", color=BLUE).next_to(p, DOWN, buff=0.2)
        q_label = tex("Q", color=BLUE).next_to(q, DOWN, buff=0.2)

        with self.beat("s1b1") as d:
            s = self.sentence(1)
            self.play(Write(title), run_time=0.3 * s)
            self.play(LaggedStart(GrowFromCenter(p), GrowFromCenter(q), Write(p_label), Write(q_label),
                                  lag_ratio=0.2), run_time=0.4 * s)

        xt, yt = ValueTracker(-1.6), ValueTracker(1.5)
        x = always_redraw(lambda: Dot([xt.get_value(), yt.get_value(), 0], radius=0.1, color=YELLOW))
        x_label = tex("X", color=YELLOW).add_updater(
            lambda m: m.next_to(x, UP if yt.get_value() >= 0 else DR, buff=0.1))
        to_p = always_redraw(lambda: Line(x.get_center(), p.get_center(), color=GREY_B))
        to_q = always_redraw(lambda: Line(x.get_center(), q.get_center(), color=GREY_B))
        dist_p = DecimalNumber(0, num_decimal_places=2, font_size=32)
        dist_q = DecimalNumber(0, num_decimal_places=2, font_size=32)
        readout = VGroup(body_text("to P", font_size=28), dist_p, body_text("to Q", font_size=28), dist_q)
        readout.arrange_in_grid(rows=2, cols=2, buff=(0.4, 0.25))
        to_region(readout, "right").to_edge(RIGHT, buff=SAFE + 0.5)
        dist_p.add_updater(lambda m: m.set_value(np.linalg.norm(x.get_center() - p.get_center())))
        dist_q.add_updater(lambda m: m.set_value(np.linalg.norm(x.get_center() - q.get_center())))

        with self.beat("s1b2") as d:
            s = self.sentence(1)
            self.play(FadeIn(x, x_label), run_time=0.25 * s)
            self.play(xt.animate.set_value(1.6), run_time=0.55 * s)
            s = self.sentence(2)
            self.play(FadeIn(to_p, to_q, readout), run_time=0.3 * s)
            self.play(xt.animate.set_value(0), run_time=0.5 * s)

        bisector = DashedLine(2.1 * UP, 2.1 * DOWN, color=TEAL)
        equal = tex(r"d(X,P)", r"=", r"d(X,Q)")
        to_region(equal, "bottom")

        with self.beat("s1b3") as d:
            s = self.sentence(1)
            self.play(Indicate(readout, color=HIGHLIGHT), run_time=0.4 * s)
            self.play(Write(equal), run_time=0.4 * s)
            s = self.sentence(2)
            self.play(yt.animate.set_value(-1.5), Create(bisector), run_time=0.7 * s)

        with self.beat("s1b4") as d:
            s = self.sentence(1)
            for m in (x, x_label, to_p, to_q, dist_p, dist_q):
                m.clear_updaters()
            self.play(FadeOut(x, x_label, to_p, to_q, readout), run_time=0.15 * s)
            name = body_text("perpendicular bisector", font_size=28, color=TEAL)
            name.next_to(bisector, RIGHT, buff=0.3).shift(UP)
            self.play(Indicate(bisector, color=HIGHLIGHT), FadeIn(name, shift=0.2 * LEFT), run_time=0.35 * s)
            self.play(Circumscribe(equal, color=HIGHLIGHT), run_time=0.3 * s)
