from edscene import *


def pt(x, y):
    return np.array([x, y, 0.0])


def with_bg(m, buff=0.12, opacity=1):
    bg = BackgroundRectangle(m, color=BG, fill_opacity=opacity, buff=buff)
    return VGroup(bg, m)


def caption(m):
    # bottom band, pushed to the left edge so it never covers R, the teal line or the gold side
    fit_width(m, 5.8)
    to_region(m, "bottom")
    m.to_edge(LEFT, buff=SAFE + 0.2)
    return with_bg(m)


def num_label(s, color):
    return tex(s, color=color).scale(0.7)


class S4Scene(EdScene):
    def construct(self):
        # ---------- shared setup ----------
        plane = NumberPlane(
            x_range=[-7, 7, 1], y_range=[-4, 4, 1], x_length=14, y_length=8,
            background_line_style={"stroke_color": GREY_B, "stroke_opacity": 0.25, "stroke_width": 1},
        )
        plane.get_axes().set_stroke(color=GREY_B, opacity=0.25)
        plane.set_z_index(-2)

        A_P, B_P, M_P = pt(-2, -1), pt(2, 1), ORIGIN
        Q_P, X_P, R_P = pt(2, -1), pt(0.5, -1), pt(0.5, -2.5)

        # safe-area limits for lines and shading
        YMAX, XMAX = 3.5, 6.6

        a_dot = Dot(A_P, radius=0.1, color=BLUE).set_z_index(1)
        b_dot = Dot(B_P, radius=0.1, color=GOLD).set_z_index(1)
        m_dot = Dot(M_P, radius=0.09, color=PURPLE).set_z_index(1)
        a_lab = tex("A", color=BLUE).next_to(a_dot, LEFT, buff=0.15)
        b_lab = tex("B", color=GOLD).next_to(b_dot, RIGHT, buff=0.15)
        m_lab = tex("M", color=PURPLE).scale(0.8).next_to(m_dot, LEFT, buff=0.15)
        seg_ab = Line(A_P, B_P, color=GREY_B, stroke_width=3)
        # bisector y = -2x clipped to the safe area
        bisector = Line(pt(-YMAX / 2, YMAX), pt(YMAX / 2, -YMAX), color=TEAL, stroke_width=5)
        right_angle = RightAngle(Line(M_P, B_P), Line(M_P, pt(-1, 2)), length=0.25, color=PURPLE)

        q_dot = Dot(Q_P, radius=0.1, color=YELLOW).set_z_index(1)
        q_lab = tex("Q", color=YELLOW).next_to(q_dot, RIGHT, buff=0.15)

        # ---------- s4b1 ----------
        with self.beat("s4b1") as d:
            self.play(FadeIn(plane), run_time=0.12 * d)
            self.play(LaggedStart(
                Create(seg_ab), GrowFromCenter(a_dot), GrowFromCenter(b_dot), Write(a_lab), Write(b_lab),
                Create(bisector), GrowFromCenter(m_dot), Write(m_lab), Create(right_angle),
                lag_ratio=0.12), run_time=0.4 * d)
            self.play(GrowFromCenter(q_dot), FadeIn(q_lab), run_time=0.18 * d)

        # ---------- s4b2 ----------
        seg_qa = Line(Q_P, A_P, color=BLUE, stroke_width=5)
        x_dot = Dot(X_P, radius=0.1, color=WHITE).set_z_index(1)
        x_lab = tex("X", color=WHITE).scale(0.85).next_to(x_dot, DL, buff=0.08)

        with self.beat("s4b2") as d:
            self.play(Indicate(VGroup(q_dot, q_lab), color=HIGHLIGHT), run_time=0.15 * d)
            self.play(Create(seg_qa), run_time=0.3 * d)
            self.play(GrowFromCenter(x_dot), Write(x_lab), run_time=0.2 * d)

        # ---------- s4b3 ----------
        seg_qx = Line(Q_P, X_P, color=BLUE, stroke_width=5)
        seg_xa = Line(X_P, A_P, color=BLUE, stroke_width=5)
        seg_xb = Line(X_P, B_P, color=GOLD, stroke_width=5)
        lab_xa = num_label("2.5", BLUE).next_to(pt(-0.75, -1), DOWN, buff=0.15)
        lab_xb = num_label("2.5", GOLD).next_to(pt(1.25, 0), DR, buff=0.1)

        with self.beat("s4b3") as d:
            self.remove(seg_qa)
            self.add(seg_qx, seg_xa)
            self.play(seg_xa.animate.set_stroke(width=9), FadeIn(lab_xa), run_time=0.25 * d)
            self.play(seg_xa.animate.set_stroke(width=5), run_time=0.1 * d)
            self.play(Create(seg_xb), FadeIn(lab_xb), run_time=0.3 * d)

        # ---------- s4b4 ----------
        bent = VMobject(color=YELLOW, stroke_width=7)
        bent.set_points_as_corners([Q_P, X_P, B_P])
        lab_qx = num_label("1.5", YELLOW).next_to(pt(1.25, -1), DOWN, buff=0.15)
        eq1 = tex(r"QA", r"=", r"QX", r"+", r"XB", r"=", r"1.5", r"+", r"2.5", r"=", r"4")
        eq1[0].set_color(BLUE)
        eq1[2].set_color(YELLOW)
        eq1[4].set_color(GOLD)
        cap1 = caption(eq1)

        with self.beat("s4b4") as d:
            self.play(Create(bent), FadeIn(lab_qx), run_time=0.3 * d)
            self.play(FadeIn(cap1[0]), Write(eq1), run_time=0.4 * d)

        # ---------- s4b5 ----------
        seg_qb = Line(Q_P, B_P, color=GOLD, stroke_width=6)
        lab_qb = num_label("2", GOLD).next_to(pt(2, 0), RIGHT, buff=0.15)
        eq2 = tex(r"QB", r"=", r"2", r"<", r"4", r"=", r"QA")
        eq2[0].set_color(GOLD)
        eq2[2].set_color(GOLD)
        eq2[6].set_color(BLUE)
        cap2 = caption(eq2)

        with self.beat("s4b5") as d:
            self.play(Create(seg_qb), FadeIn(lab_qb), run_time=0.25 * d)
            self.play(TransformMatchingTex(eq1, eq2), ReplacementTransform(cap1[0], cap2[0]),
                      run_time=0.3 * d)
            self.play(Indicate(VGroup(seg_qb, lab_qb), color=HIGHLIGHT), run_time=0.2 * d)

        # ---------- s4b6 ----------
        # half-planes clipped to the safe area, split along the (clipped) bisector
        top_b, bot_b = pt(-YMAX / 2, YMAX), pt(YMAX / 2, -YMAX)
        shade_a = Polygon(top_b, pt(-XMAX, YMAX), pt(-XMAX, -YMAX), bot_b,
                          stroke_width=0, fill_color=BLUE, fill_opacity=0.15).set_z_index(-1)
        shade_b = Polygon(top_b, pt(XMAX, YMAX), pt(XMAX, -YMAX), bot_b,
                          stroke_width=0, fill_color=GOLD, fill_opacity=0.15).set_z_index(-1)
        cap3 = caption(body_text("closer to the site on your side", font_size=30))

        with self.beat("s4b6") as d:
            self.play(FadeOut(q_dot, q_lab, x_dot, x_lab, seg_qx, seg_xa, seg_xb, seg_qb,
                              lab_xa, lab_xb, lab_qx, lab_qb, bent, cap2[0], eq2),
                      run_time=0.15 * d)
            self.play(FadeIn(shade_a), FadeIn(shade_b), run_time=0.3 * d)
            self.play(FadeIn(cap3), run_time=0.2 * d)

        # ---------- s4b7 ----------
        red_line = Line(pt(0, -YMAX), pt(0, YMAX), color=RED, stroke_width=5)
        cap4 = caption(body_text("left or right of M?", font_size=30))

        with self.beat("s4b7") as d:
            self.play(Create(red_line), run_time=0.3 * d)
            self.play(ReplacementTransform(cap3, cap4), run_time=0.25 * d)

        # ---------- s4b8 ----------
        r_dot = Dot(R_P, radius=0.1, color=YELLOW).set_z_index(1)
        r_lab = tex("R", color=YELLOW).next_to(r_dot, DOWN, buff=0.12)
        seg_ra = Line(R_P, A_P, color=BLUE, stroke_width=5)
        seg_rb = Line(R_P, B_P, color=GOLD, stroke_width=5)
        lab_ra = num_label(r"\approx 2.92", BLUE).next_to(pt(-0.75, -1.75), DL, buff=0.1)
        lab_rb = num_label(r"\approx 3.81", GOLD).next_to(pt(1.25, -0.75), RIGHT, buff=0.2)
        cross = VGroup(Line(pt(-0.3, -1.7), pt(0.3, -1.1)), Line(pt(-0.3, -1.1), pt(0.3, -1.7)))
        cross.set_stroke(RED, width=8).set_z_index(2)

        with self.beat("s4b8") as d:
            self.play(GrowFromCenter(r_dot), FadeIn(r_lab), run_time=0.12 * d)
            self.wait(0.2 * d)
            self.play(LaggedStart(
                AnimationGroup(Create(seg_ra), FadeIn(lab_ra)),
                AnimationGroup(Create(seg_rb), FadeIn(lab_rb)),
                lag_ratio=0.5), run_time=0.28 * d)
            self.play(Create(cross), Flash(cross.get_center(), color=RED), run_time=0.1 * d)
            self.play(FadeOut(red_line, cross, cap4), run_time=0.12 * d)

        # ---------- s4b9 ----------
        title1 = title_text("The border is the bisector")
        tbg1 = BackgroundRectangle(title1, color=BG, fill_opacity=1, buff=0.15)

        with self.beat("s4b9") as d:
            self.play(FadeOut(r_dot, r_lab, seg_ra, seg_rb, lab_ra, lab_rb), run_time=0.15 * d)
            self.play(Indicate(bisector, color=HIGHLIGHT, scale_factor=1.0), run_time=0.25 * d)
            self.play(FadeIn(tbg1), Write(title1), run_time=0.3 * d)

        # ---------- s4b10 ----------
        recap = VGroup(*[body_text(s, font_size=28) for s in (
            "midpoint + right angle", "on the line: tie", "off the line: your side wins")])
        recap.arrange(DOWN, aligned_edge=LEFT, buff=0.35)
        fit_width(recap, 4.2)
        to_region(recap, "right")
        recap.to_edge(RIGHT, buff=SAFE + 0.1).shift(DOWN)
        recap_bg = BackgroundRectangle(recap, color=BG, fill_opacity=0.85, buff=0.2)

        with self.beat("s4b10") as d:
            self.play(FadeIn(recap_bg), Write(recap[0]), run_time=0.2 * d)
            self.play(Indicate(VGroup(m_dot, right_angle), color=HIGHLIGHT), run_time=0.12 * d)
            self.play(Write(recap[1]), run_time=0.2 * d)
            self.wait(0.1 * d)
            self.play(Write(recap[2]), run_time=0.2 * d)

        # ---------- s4b11 ----------
        title2 = title_text("Next: Voronoi diagrams")
        tbg2 = BackgroundRectangle(title2, color=BG, fill_opacity=1, buff=0.15)
        c3 = Dot(pt(3, -2), radius=0.1, color=WHITE).set_z_index(1)
        # bisector of B and C3: (2.5,-0.5) + t(3,1), clipped to the safe area
        dash_bc = DashedLine(pt(-6.5, -3.5), pt(6.6, 0.8667), color=GREY_B, stroke_width=4)
        # bisector of A and C3: (0.5,-1.5) + t(1,5), clipped below the title band
        dash_ac = DashedLine(pt(0.1, -3.5), pt(1.26, 2.3), color=GREY_B, stroke_width=4)

        with self.beat("s4b11") as d:
            self.play(FadeOut(recap, recap_bg, shade_a, shade_b), run_time=0.15 * d)
            self.play(ReplacementTransform(title1, title2), ReplacementTransform(tbg1, tbg2),
                      run_time=0.2 * d)
            self.play(GrowFromCenter(c3), run_time=0.1 * d)
            self.play(Create(dash_bc), Create(dash_ac), run_time=0.3 * d)
