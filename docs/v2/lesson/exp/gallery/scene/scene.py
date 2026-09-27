from edscene import *


class Gallery(EdScene):
    def construct(self):
        with self.beat("g1") as d:
            s = self.sentence(1)
            t = title_text("A leveraged buyout, start to exit")
            f = flow(["Raise fund", "Buy company", "Improve it", "Sell it"])
            to_region(f, "center")
            self.play(Write(t), run_time=0.5 * s)
            s = self.sentence(2)
            self.play(LaggedStart(*[FadeIn(x) for x in f.steps], *[GrowArrow(a) for a in f.arrows], lag_ratio=0.2),
                      run_time=0.8 * s)
        with self.beat("g2") as d:
            self.clear_stage(run_time=0.3)
            tl = timeline([(1976, "1976", "KKR founded"), (1989, "1989", "RJR Nabisco"), (2007, "2007", "Buyout peak"),
                           (2020, "2020", "Record dry powder")], start=1970, end=2025)
            to_region(tl, "center")
            self.play(Create(tl.line), FadeIn(*tl.ticks, *tl.dates, *tl.labels), run_time=0.5 * d)
        with self.beat("g3") as d:
            self.clear_stage(run_time=0.3)
            sb = stack_bar([("Equity", 30, GOLD), ("Debt", 70, BLUE)], fmt="${:g}M")
            price = body_text("Price $100M")
            grp = VGroup(sb, price.next_to(sb, UP, buff=0.3))
            to_region(grp, "left")
            self.play(FadeIn(grp), run_time=0.5 * d)
        with self.beat("g4") as d:
            self.clear_stage(run_time=0.3)
            w = waterfall([("Equity in", 30), ("Earnings growth", 45), ("Debt repaid", 40), ("Multiple", 15), ("Fees", -10)],
                          fmt="${:g}M", end_label="Equity out", colors=(GOLD, GREEN, RED, GOLD))
            to_region(w, "center")
            self.play(LaggedStart(*[GrowFromEdge(b, DOWN) for b in w.bars], lag_ratio=0.2), FadeIn(*w.values, *w.names, *w.links), run_time=0.6 * d)
        with self.beat("g5") as d:
            self.clear_stage(run_time=0.3)
            b = bars([1.0, 2.5, 3.2], ["Year 0", "Year 3", "Year 5"], [GOLD, GOLD, GOLD], fmt="{:g}x")
            to_region(b, "right")
            self.play(FadeIn(b), run_time=0.5 * d)
        with self.beat("g6") as d:
            self.clear_stage(run_time=0.3)
            tb = table([["Seared", "Brown crust", "Rich"], ["Boiled", "Grey", "Plain"], ["Crowded pan", "Steamed", "Flat"]],
                       header=["Method", "Surface", "Flavor"])
            to_region(tb, "center")
            self.play(FadeIn(tb.grid), LaggedStart(*[FadeIn(r) for r in tb.rows], lag_ratio=0.3), run_time=0.6 * d)
        with self.beat("g7") as d:
            self.clear_stage(run_time=0.3)
            pan = VGroup(Rectangle(width=6, height=0.35, fill_color=GREY_D, fill_opacity=1, stroke_color=GREY_B),
                         Rectangle(width=2.5, height=0.2, fill_color=GREY_D, fill_opacity=1, stroke_color=GREY_B))
            pan[1].next_to(pan[0], RIGHT, buff=0).shift(0.1 * UP)
            steak = RoundedRectangle(corner_radius=0.2, width=3.6, height=1.0, fill_color=RED_E, fill_opacity=1, stroke_width=0)
            crust = Rectangle(width=3.6, height=0.12, fill_color=ORANGE, fill_opacity=1, stroke_width=0)
            steak.next_to(pan[0], UP, buff=0); crust.align_to(steak, DOWN).move_to(steak.get_bottom() + 0.06 * UP)
            heat = VGroup(*[Arrow(DOWN * 0.9, DOWN * 0.25, color=RED, buff=0, stroke_width=5).shift(x * RIGHT) for x in (-2, -1, 0, 1, 2)])
            heat.next_to(pan[0], DOWN, buff=0.1)
            sch = VGroup(pan, steak, crust, heat)
            to_region(sch, "center")
            c1 = callout("Browned crust", crust.get_left(), direction=UL, length=0.8)
            c2 = callout("Hot pan", pan[0].get_right() + 0.1 * LEFT, direction=DR, length=0.6)
            self.play(FadeIn(pan), FadeIn(steak), run_time=0.3 * d)
            self.play(LaggedStart(*[GrowArrow(a) for a in heat], lag_ratio=0.1), FadeIn(crust), FadeIn(c1), FadeIn(c2), run_time=0.4 * d)
        with self.beat("g8") as d:
            self.clear_stage(run_time=0.3)
            nl = NumberLine(x_range=[0, 250, 50], length=10, include_numbers=True, font_size=26, color=GREY_B)
            unit = body_text("°C", font_size=26, color=DIM).next_to(nl, RIGHT, buff=0.2)
            marks = VGroup(*[VGroup(Triangle(fill_opacity=1, color=c).scale(0.12).rotate(PI).next_to(nl.n2p(v), UP, buff=0.05),
                                    Text(lbl, font_size=26, color=c)) for v, lbl, c in [(100, "Water boils", BLUE), (140, "Browning speeds up", ORANGE), (170, "Sugar caramelizes", GOLD)]])
            for i, m in enumerate(marks):
                m[1].next_to(m[0], UP, buff=0.15 + 0.55 * i)
            g = VGroup(nl, unit, marks)
            to_region(g, "center")
            self.play(Create(nl), FadeIn(unit), LaggedStart(*[FadeIn(m) for m in marks], lag_ratio=0.3), run_time=0.6 * d)
