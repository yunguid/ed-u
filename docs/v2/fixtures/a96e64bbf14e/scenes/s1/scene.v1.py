from edscene import *


def pt(x, y):
    return np.array([x, y, 0.0])


def banded(m):
    bg = BackgroundRectangle(m, color=BG, fill_opacity=1, buff=0.15)
    g = VGroup(bg, m)
    g.set_z_index(5)
    return g


def make_title(s):
    t = title_text(s)
    t.to_edge(RIGHT, buff=SAFE + 0.1)
    return banded(t)


def make_caption(s):
    c = body_text(s, font_size=30)
    fit_width(c, 7)
    to_region(c, "bottom")
    c.to_edge(LEFT, buff=SAFE + 0.1)
    return banded(c)


def small_num(s, color):
    return tex(s, color=color).scale(0.65)


def tip(apex, u):
    u = u / np.linalg.norm(u)
    n = np.array([-u[1], u[0], 0.0])
    return Polygon(apex, apex - 0.3 * u + 0.13 * n, apex - 0.3 * u - 0.13 * n,
                   color=TEAL, fill_opacity=1, stroke_width=0)


class S1Scene(EdScene):
    def construct(self):
        # ---------- shared setup ----------
        plane = NumberPlane(
            x_range=[-7, 7, 1], y_range=[-4, 4, 1], x_length=14, y_length=8,
            background_line_style={"stroke_color": GREY_B, "stroke_width": 1, "stroke_opacity": 0.25},
        )
        plane.x_axis.set_stroke(color=GREY_B, opacity=0.4, width=1.5)
        plane.y_axis.set_stroke(color=GREY_B, opacity=0.4, width=1.5)
        plane.set_z_index(-2)

        A, B, M = pt(-2, -1), pt(2, 1), pt(0, 0)
        a_dot = Dot(A, radius=0.1, color=BLUE).set_z_index(3)
        b_dot = Dot(B, radius=0.1, color=GOLD).set_z_index(3)
        a_lab = tex("A", color=BLUE).next_to(a_dot, UL, buff=0.1)
        b_lab = tex("B", color=GOLD).next_to(b_dot, UR, buff=0.1)

        title = make_title("Where is the border?")

        # ---------- s1b1 ----------
        with self.beat("s1b1") as d:
            self.play(FadeIn(plane), run_time=0.2 * d)
            self.play(Write(title), run_time=0.25 * d)
            self.play(LaggedStart(GrowFromCenter(a_dot), Write(a_lab), GrowFromCenter(b_dot), Write(b_lab),
                                  lag_ratio=0.25), run_time=0.35 * d)

        # ---------- s1b2 ----------
        Q = pt(2, -1)
        q_dot = Dot(Q, radius=0.1, color=YELLOW).set_z_index(3)
        q_lab = tex("Q", color=YELLOW).next_to(q_dot, DR, buff=0.1)
        qa = Line(Q, A, color=BLUE, stroke_width=4)
        qb = Line(Q, B, color=GOLD, stroke_width=4)
        qa_lab = small_num("4", BLUE).next_to(pt(0, -1), DOWN, buff=0.15)
        qb_lab = small_num("2", GOLD).next_to(pt(2, 0), RIGHT, buff=0.15)

        with self.beat("s1b2") as d:
            self.play(GrowFromCenter(q_dot), Write(q_lab), run_time=0.12 * d)
            self.play(Create(qa), FadeIn(qa_lab), run_time=0.2 * d)
            self.play(Create(qb), FadeIn(qb_lab), run_time=0.2 * d)
            self.play(Indicate(VGroup(qb, qb_lab), color=HIGHLIGHT), run_time=0.2 * d)

        # ---------- s1b3 ----------
        a_side = VGroup(*[Dot(pt(x, y), radius=0.07, color=BLUE) for x, y in [(-3, -2), (-3, 0), (-1, -2)]])
        b_side = VGroup(*[Dot(pt(x, y), radius=0.07, color=GOLD) for x, y in [(3, 2), (3, 0), (1, 2)]])
        cap1 = make_caption("switch: distances equal")

        with self.beat("s1b3") as d:
            self.play(FadeOut(q_dot, q_lab, qa, qb, qa_lab, qb_lab), run_time=0.1 * d)
            self.play(LaggedStart(*[FadeIn(m, scale=0.5) for m in list(a_side) + list(b_side)],
                                  lag_ratio=0.2), run_time=0.35 * d)
            self.play(FadeIn(cap1), run_time=0.2 * d)

        # ---------- s1b4 ----------
        ab = Line(A, B, color=GREY_B, stroke_width=4)
        m_dot = Dot(M, radius=0.1, color=PURPLE).set_z_index(3)
        m_lab = tex("M", color=PURPLE).next_to(m_dot, LEFT + 0.3 * UP, buff=0.12)
        half_a = Line(M, A, color=BLUE, stroke_width=5)
        half_b = Line(M, B, color=GOLD, stroke_width=5)
        ma_lab = small_num(r"\approx 2.24", BLUE).move_to(pt(-1.65, 0.15))
        mb_lab = small_num(r"\approx 2.24", GOLD).move_to(pt(1.65, -0.15))

        with self.beat("s1b4") as d:
            self.play(FadeOut(a_side, b_side, cap1), run_time=0.08 * d)
            self.play(Create(ab), run_time=0.15 * d)
            self.play(GrowFromCenter(m_dot), Write(m_lab), run_time=0.15 * d)
            self.play(Create(half_a), Create(half_b), run_time=0.15 * d)
            self.play(FadeIn(ma_lab), FadeIn(mb_lab), run_time=0.2 * d)

        # ---------- s1b5 ----------
        qmark = tex("?").scale(1.3).next_to(m_dot, UR, buff=0.15)
        cap2 = make_caption("All equal-distance points: what shape?")

        with self.beat("s1b5") as d:
            self.play(FadeIn(qmark, scale=0.6), run_time=0.2 * d)
            self.play(FadeIn(cap2), run_time=0.25 * d)

        # ---------- s1b6 ----------
        P = pt(1, -2)
        p_dot = Dot(P, radius=0.1, color=YELLOW).set_z_index(4)
        p_lab = tex("P", color=YELLOW).next_to(p_dot, RIGHT, buff=0.15)
        leg1 = DashedLine(P, pt(-2, -2), color=GREY_B)
        leg2 = DashedLine(pt(-2, -2), A, color=GREY_B)
        leg1_lab = small_num("3", GREY_B).next_to(leg1, DOWN, buff=0.12)
        leg2_lab = small_num("1", GREY_B).next_to(leg2, LEFT, buff=0.12)
        pa = Line(P, A, color=BLUE, stroke_width=4)
        pb = Line(P, B, color=GOLD, stroke_width=4)
        pa_lab = small_num(r"\approx 3.16", BLUE).move_to(pt(-0.7, -1.95))
        pb_lab = small_num(r"\approx 3.16", GOLD).next_to(pt(1.5, -0.5), RIGHT, buff=0.2)

        with self.beat("s1b6") as d:
            self.play(FadeOut(qmark, cap2, ma_lab, mb_lab), run_time=0.06 * d)
            self.play(GrowFromCenter(p_dot), Write(p_lab), run_time=0.08 * d)
            self.play(Create(leg1), FadeIn(leg1_lab), run_time=0.12 * d)
            self.play(Create(leg2), FadeIn(leg2_lab), run_time=0.1 * d)
            self.play(FadeOut(leg1, leg2, leg1_lab, leg2_lab), run_time=0.06 * d)
            self.play(Create(pa), FadeIn(pa_lab), run_time=0.14 * d)
            self.play(Create(pb), FadeIn(pb_lab), run_time=0.14 * d)
            self.play(Flash(pa_lab, color=HIGHLIGHT), Flash(pb_lab, color=HIGHLIGHT), run_time=0.12 * d)

        # ---------- s1b7 ----------
        tie_pts = [pt(-1.5, 3), pt(-1, 2), pt(-0.5, 1), pt(0.5, -1), pt(1.5, -3)]
        ties = VGroup(*[Dot(p, radius=0.09, color=YELLOW).set_z_index(4) for p in tie_pts])
        bis = Line(pt(-1.95, 3.9), pt(1.95, -3.9), color=TEAL, stroke_width=5).set_z_index(1)

        with self.beat("s1b7") as d:
            self.play(FadeOut(pa, pb, pa_lab, pb_lab), run_time=0.06 * d)
            for dot, p in zip(ties, tie_pts):
                sa = Line(p, A, color=BLUE, stroke_width=3)
                sb = Line(p, B, color=GOLD, stroke_width=3)
                self.play(GrowFromCenter(dot), Create(sa), Create(sb), run_time=0.07 * d)
                self.play(FadeOut(sa, sb), run_time=0.045 * d)
            self.play(Create(bis), run_time=0.14 * d)

        # ---------- s1b8 ----------
        right = RightAngle(Line(M, B), Line(M, pt(-1, 2)), length=0.25, color=PURPLE).set_z_index(2)
        perp = np.array([-1.0, 2.0, 0.0]) / np.sqrt(5)
        ticks = VGroup(
            Line(pt(-1, -0.5) - 0.15 * perp, pt(-1, -0.5) + 0.15 * perp, color=WHITE, stroke_width=4),
            Line(pt(1, 0.5) - 0.15 * perp, pt(1, 0.5) + 0.15 * perp, color=WHITE, stroke_width=4),
        ).set_z_index(2)
        title2 = make_title("perpendicular bisector")

        with self.beat("s1b8") as d:
            self.play(Create(right), run_time=0.12 * d)
            self.play(Create(ticks), run_time=0.12 * d)
            self.play(Indicate(VGroup(half_a, half_b, ticks), color=HIGHLIGHT), run_time=0.18 * d)
            self.play(ReplacementTransform(title, title2), run_time=0.2 * d)

        # ---------- s1b9 ----------
        tips = VGroup(tip(pt(-1.75, 3.5), np.array([-1.0, 2.0, 0.0])),
                      tip(pt(1.75, -3.5), np.array([1.0, -2.0, 0.0]))).set_z_index(2)
        cap3 = make_caption("the line of ties")

        with self.beat("s1b9") as d:
            self.play(FadeOut(ties), run_time=0.12 * d)
            self.play(FadeIn(tips, scale=0.5), Indicate(bis, color=TEAL, scale_factor=1.02), run_time=0.18 * d)
            self.play(FadeIn(cap3), run_time=0.2 * d)
