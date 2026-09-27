from edscene import *


A = np.array([-2.0, -1.0, 0.0])
B = np.array([2.0, 1.0, 0.0])
M = np.array([0.0, 0.0, 0.0])
TEAL_TOP = np.array([-1.95, 3.9, 0.0])
TEAL_BOT = np.array([1.95, -3.9, 0.0])
BIS_DIR = np.array([-1.0, 2.0, 0.0]) / np.sqrt(5)
AB_NORMAL = np.array([-1.0, 2.0, 0.0]) / np.sqrt(5)


def banded(text_mob):
    bg = BackgroundRectangle(text_mob, color=BG, fill_opacity=1, buff=0.12)
    return VGroup(bg, text_mob).set_z_index(10)


def caption(s):
    cap = body_text(s, font_size=30)
    to_region(cap, "bottom")
    cap.to_edge(LEFT, buff=SAFE + 0.2)
    return banded(cap)


def tick(center):
    return Line(center - 0.15 * AB_NORMAL, center + 0.15 * AB_NORMAL, color=WHITE, stroke_width=4).set_z_index(2)


class S2Scene(EdScene):
    def construct(self):
        # ---------- shared setup ----------
        plane = NumberPlane(
            x_range=[-7, 7, 1], y_range=[-4, 4, 1], x_length=14, y_length=8,
            background_line_style={"stroke_color": GREY_B, "stroke_opacity": 0.25, "stroke_width": 1},
        )
        plane.get_axes().set_stroke(color=GREY_B, opacity=0.25)
        plane.set_z_index(-10)

        title = title_text("Why every point ties")
        title_grp = banded(title)

        ma_seg = Line(M, A, color=GREY_B).set_z_index(0)
        mb_seg = Line(M, B, color=GREY_B).set_z_index(0)
        ab = VGroup(ma_seg, mb_seg)
        bisector = Line(TEAL_TOP, TEAL_BOT, color=TEAL, stroke_width=5).set_z_index(1)

        a_dot = Dot(A, radius=0.1, color=BLUE).set_z_index(3)
        b_dot = Dot(B, radius=0.1, color=GOLD).set_z_index(3)
        m_dot = Dot(M, radius=0.1, color=PURPLE).set_z_index(3)
        a_label = tex("A", color=BLUE, font_size=40).next_to(a_dot, LEFT, buff=0.15).set_z_index(3)
        b_label = tex("B", color=GOLD, font_size=40).next_to(b_dot, RIGHT, buff=0.15).set_z_index(3)
        m_label = tex("M", color=PURPLE, font_size=40).move_to(M + 0.5 * np.array([-0.95, 0.32, 0.0]))
        m_label.set_z_index(3)
        ra0 = RightAngle(Line(M, B), Line(M, np.array([-1.0, 2.0, 0.0])), length=0.25, color=PURPLE)
        ra0.set_z_index(2)

        # ---------- the test point P, driven by a tracker ----------
        tp = ValueTracker(1.0)

        def P():
            return tp.get_value() * np.array([1.0, -2.0, 0.0])

        p_dot = always_redraw(lambda: Dot(P(), radius=0.1, color=YELLOW).set_z_index(4))
        p_label = tex("P", color=YELLOW, font_size=40).set_z_index(4)
        p_label.next_to(P(), RIGHT, buff=0.2)
        p_label.add_updater(lambda m: m.next_to(p_dot, RIGHT, buff=0.2))
        pm = always_redraw(lambda: Line(P(), M, color=WHITE, stroke_width=4).set_z_index(1))

        with self.beat("s2b1") as d:
            self.play(FadeIn(plane), Write(title_grp), run_time=0.1 * d)
            self.play(LaggedStart(
                Create(ab), Create(bisector),
                GrowFromCenter(a_dot), GrowFromCenter(b_dot), GrowFromCenter(m_dot),
                FadeIn(a_label), FadeIn(b_label), FadeIn(m_label), Create(ra0),
                lag_ratio=0.12), run_time=0.3 * d)
            self.play(GrowFromCenter(p_dot), FadeIn(p_label), run_time=0.12 * d)
            self.play(Create(pm), run_time=0.15 * d)

        # ---------- triangle P, M, A ----------
        tri_a = always_redraw(lambda: Polygon(P(), M, A, stroke_width=0, fill_color=BLUE,
                                              fill_opacity=0.2).set_z_index(-5))
        pa = always_redraw(lambda: Line(P(), A, color=BLUE, stroke_width=5).set_z_index(1))
        ra_a = RightAngle(Line(M, A), Line(M, np.array([1.0, -2.0, 0.0])), length=0.25, color=PURPLE)
        ra_a.set_z_index(2)

        with self.beat("s2b2") as d:
            self.play(FadeIn(tri_a), Create(pa), run_time=0.25 * d)
            self.play(Create(ra_a), run_time=0.15 * d)
            self.wait(0.1 * d)
            self.play(Indicate(VGroup(pm, ma_seg), color=HIGHLIGHT, scale_factor=1.05), run_time=0.2 * d)

        # ---------- triangle P, M, B ----------
        tri_b = always_redraw(lambda: Polygon(P(), M, B, stroke_width=0, fill_color=GOLD,
                                              fill_opacity=0.2).set_z_index(-5))
        pb = always_redraw(lambda: Line(P(), B, color=GOLD, stroke_width=5).set_z_index(1))
        ra_b = RightAngle(Line(M, B), Line(M, np.array([1.0, -2.0, 0.0])), length=0.25, color=PURPLE)
        ra_b.set_z_index(2)

        with self.beat("s2b3") as d:
            self.play(FadeIn(tri_b), Create(pb), run_time=0.25 * d)
            self.play(Create(ra_b), run_time=0.15 * d)
            self.wait(0.1 * d)
            self.play(Indicate(VGroup(pm, mb_seg), color=HIGHLIGHT, scale_factor=1.05), run_time=0.2 * d)

        # ---------- shared side, equal halves ----------
        ticks = VGroup(tick((A + M) / 2), tick((B + M) / 2))
        cap1 = caption("shared side, equal halves")

        with self.beat("s2b4") as d:
            self.play(Indicate(pm, color=YELLOW, scale_factor=1.05), run_time=0.2 * d)
            self.play(LaggedStart(Create(ticks[0]), Create(ticks[1]), lag_ratio=0.3), run_time=0.2 * d)
            self.wait(0.1 * d)
            self.play(Indicate(VGroup(ra_a, ra_b), color=HIGHLIGHT), FadeIn(cap1), run_time=0.2 * d)

        # ---------- Pythagoras panel ----------
        fs = 36
        r1 = tex(r"PA^2", r"=", r"PM^2", r"+", r"MA^2", font_size=fs)
        r1[0].set_color(BLUE)
        r2 = tex(r"=", r"5", r"+", r"5", r"=", r"10", font_size=fs)
        r2.next_to(r1, DOWN, buff=0.2).align_to(r1[1], LEFT)
        r3 = tex(r"PB^2", r"=", r"PM^2", r"+", r"MB^2", font_size=fs)
        r3[0].set_color(GOLD)
        r4 = tex(r"=", r"5", r"+", r"5", r"=", r"10", font_size=fs)
        r4.next_to(r3, DOWN, buff=0.2).align_to(r3[1], LEFT)
        r5 = tex(r"PA", r"=", r"PB", font_size=44)
        r5[0].set_color(BLUE)
        r5[2].set_color(GOLD)
        panel = VGroup(VGroup(r1, r2), VGroup(r3, r4), r5).arrange(DOWN, buff=0.4)
        to_region(panel, "right")
        panel.to_edge(RIGHT, buff=SAFE)
        panel_bg = BackgroundRectangle(panel, color=BG, fill_opacity=0.9, buff=0.2)
        panel_all = VGroup(panel_bg, panel).set_z_index(6)

        with self.beat("s2b5") as d:
            self.play(FadeOut(cap1), FadeIn(panel_bg), Write(VGroup(r1, r2)), run_time=0.25 * d)
            self.play(Write(VGroup(r3, r4)), run_time=0.25 * d)
            self.play(Write(r5), run_time=0.12 * d)
            self.play(Indicate(r5, color=HIGHLIGHT), run_time=0.12 * d)

        # ---------- slide P along the teal line ----------
        pa_val = DecimalNumber(np.sqrt(10), num_decimal_places=2, font_size=40, color=BLUE)
        pb_val = DecimalNumber(np.sqrt(10), num_decimal_places=2, font_size=40, color=GOLD)
        pa_name = tex(r"PA", r"=", font_size=40)
        pa_name[0].set_color(BLUE)
        pb_name = tex(r"PB", r"=", font_size=40)
        pb_name[0].set_color(GOLD)
        row_a = VGroup(pa_name, pa_val).arrange(RIGHT, buff=0.2)
        row_b = VGroup(pb_name, pb_val).arrange(RIGHT, buff=0.2)
        readout = VGroup(row_a, row_b).arrange(DOWN, buff=0.35, aligned_edge=LEFT)
        to_region(readout, "right")
        readout.to_edge(RIGHT, buff=SAFE + 0.5)
        pa_val.add_updater(lambda m: m.set_value(np.linalg.norm(P() - A)))
        pb_val.add_updater(lambda m: m.set_value(np.linalg.norm(P() - B)))

        with self.beat("s2b6") as d:
            self.play(FadeOut(panel_all), FadeIn(readout), run_time=0.12 * d)
            self.play(tp.animate.set_value(1.7), run_time=0.22 * d)
            self.play(tp.animate.set_value(0.5), run_time=0.28 * d)
            self.play(tp.animate.set_value(1.0), run_time=0.2 * d)

        # ---------- the fold ----------
        cap2 = caption("fold swaps A and B")

        with self.beat("s2b7") as d:
            for m in (p_dot, p_label, pm, pa, pb, tri_a, tri_b, pa_val, pb_val):
                m.clear_updaters()
            self.play(FadeOut(tri_a, tri_b, ra_a, ra_b, readout, pm, ticks), FadeIn(cap2), run_time=0.12 * d)
            a_copy = Dot(A, radius=0.1, color=BLUE).set_z_index(5)
            self.add(a_copy)
            self.play(a_copy.animate.move_to(B), run_time=0.2 * d)
            pa_copy = pa.copy().set_z_index(2)
            self.play(Rotate(pa_copy, angle=PI, axis=BIS_DIR, about_point=M), run_time=0.25 * d)
            self.play(Indicate(pa, color=HIGHLIGHT), Indicate(VGroup(pb, pa_copy), color=HIGHLIGHT),
                      run_time=0.15 * d)

        # ---------- the tempting red line ----------
        red_line = Line(np.array([0.0, -3.9, 0.0]), np.array([0.0, 3.9, 0.0]), color=RED, stroke_width=5)
        red_line.set_z_index(1)
        red_label = tex(r"x = 0", color=RED, font_size=36)
        red_label.next_to(np.array([0.0, -2.8, 0.0]), LEFT, buff=0.15).set_z_index(3)

        with self.beat("s2b8") as d:
            self.play(FadeOut(a_copy, pa_copy, p_dot, p_label, pa, pb, cap2), run_time=0.12 * d)
            self.play(Indicate(m_dot, color=HIGHLIGHT, scale_factor=1.6), run_time=0.15 * d)
            self.play(Create(red_line), bisector.animate.set_stroke(opacity=0.3),
                      ra0.animate.set_stroke(opacity=0.3), run_time=0.3 * d)
            self.play(FadeIn(red_label), run_time=0.1 * d)

        # ---------- test W on the red line ----------
        W = np.array([0.0, 2.0, 0.0])
        w_dot = Dot(W, radius=0.1, color=YELLOW).set_z_index(4)
        w_label = tex("W", color=YELLOW, font_size=40).next_to(w_dot, LEFT, buff=0.2).set_z_index(4)
        wa = Line(W, A, color=BLUE, stroke_width=5).set_z_index(1)
        wb = Line(W, B, color=GOLD, stroke_width=5).set_z_index(1)
        wa_label = body_text("about 3.61", font_size=28, color=BLUE)
        wa_label.next_to((W + A) / 2, LEFT, buff=0.2).set_z_index(3)
        wb_label = body_text("about 2.24", font_size=28, color=GOLD)
        wb_label.next_to((W + B) / 2, UR, buff=0.1).set_z_index(3)
        cross = VGroup(Line(UL, DR), Line(UR, DL)).set_stroke(RED, width=8).scale(0.25)
        cross.move_to(np.array([0.65, 2.2, 0.0])).set_z_index(5)

        with self.beat("s2b9") as d:
            self.play(GrowFromCenter(w_dot), FadeIn(w_label), run_time=0.1 * d)
            self.play(Create(wa), FadeIn(wa_label), run_time=0.15 * d)
            self.play(Create(wb), FadeIn(wb_label), run_time=0.15 * d)
            self.wait(0.12 * d)
            self.play(GrowFromCenter(cross), run_time=0.08 * d)
            self.wait(0.06 * d)
            self.play(FadeOut(cross), run_time=0.06 * d)
            self.play(bisector.animate.set_stroke(opacity=1), ra0.animate.set_stroke(opacity=1),
                      run_time=0.1 * d)
