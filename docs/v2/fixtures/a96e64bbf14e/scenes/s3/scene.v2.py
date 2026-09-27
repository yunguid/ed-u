from edscene import *


A_PT = np.array([-2.0, -1.0, 0.0])
B_PT = np.array([2.0, 1.0, 0.0])
M_PT = np.array([0.0, 0.0, 0.0])
P_PT = np.array([1.0, -2.0, 0.0])
P2_PT = np.array([-1.0, 2.0, 0.0])
R_BIG = float(np.sqrt(10))
R_SMALL = 1.5
Y_CLIP = 3.4  # keep compass arcs inside the safe area

# Circle around A: drop the part below y = -Y_CLIP
ANG_A = float(np.arcsin((-Y_CLIP - A_PT[1]) / R_BIG))
START_A = ANG_A
SPAN_A = PI - 2 * ANG_A
# Circle around B: drop the part above y = +Y_CLIP
ANG_B = float(np.arcsin((Y_CLIP - B_PT[1]) / R_BIG))
START_B = PI - ANG_B
SPAN_B = PI + 2 * ANG_B


def backed(m, buff=0.1):
    bg = BackgroundRectangle(m, color=BG, fill_opacity=1, buff=buff)
    return VGroup(bg, m)


def sweeper(center, theta, color):
    def build():
        t = theta.get_value()
        tip = center + R_BIG * np.array([np.cos(t), np.sin(t), 0.0])
        return VGroup(
            Line(center, tip, color=color, stroke_width=3),
            Dot(tip, radius=0.06, color=color),
        )
    return always_redraw(build)


class S3Scene(EdScene):
    def construct(self):
        # ---------- shared setup ----------
        plane = NumberPlane(
            x_range=[-7, 7, 1], y_range=[-4, 4, 1], x_length=14, y_length=8,
            background_line_style={"stroke_color": GREY_B, "stroke_opacity": 0.25, "stroke_width": 1},
        )
        plane.axes.set_stroke(GREY_B, opacity=0.35)

        seg = Line(A_PT, B_PT, color=GREY_B)
        dot_a = Dot(A_PT, radius=0.1, color=BLUE).set_z_index(3)
        dot_b = Dot(B_PT, radius=0.1, color=GOLD).set_z_index(3)
        lab_a = tex("A", color=BLUE, font_size=36).move_to(A_PT + np.array([-0.35, -0.35, 0]))
        lab_b = tex("B", color=GOLD, font_size=36).move_to(B_PT + np.array([0.35, 0.35, 0]))
        dot_m = Dot(M_PT, radius=0.09, color=PURPLE).set_z_index(3)
        lab_m = tex("M", color=PURPLE, font_size=32).move_to(np.array([-0.45, 0.15, 0]))

        formula = tex(r"M", r"=", r"\left(\tfrac{-2+2}{2}, \tfrac{-1+1}{2}\right)", r"=", r"(0, 0)")
        formula[0].set_color(PURPLE)
        formula[4].set_color(PURPLE)
        to_region(formula, "top")
        title_group = backed(formula, buff=0.15).set_z_index(5)

        # ---------- s3b1: midpoint by averaging ----------
        with self.beat("s3b1") as d:
            self.play(FadeIn(plane), run_time=0.1 * d)
            self.play(LaggedStart(Create(seg), GrowFromCenter(dot_a), GrowFromCenter(dot_b),
                                  FadeIn(lab_a), FadeIn(lab_b), lag_ratio=0.2), run_time=0.15 * d)
            self.play(FadeIn(title_group[0]), Write(formula), run_time=0.3 * d)
            self.play(GrowFromCenter(dot_m), FadeIn(lab_m), run_time=0.1 * d)
            self.play(Indicate(formula[4], color=HIGHLIGHT), run_time=0.1 * d)

        # ---------- s3b2: direction A -> B ----------
        arrow = Arrow(A_PT, B_PT, buff=0, color=WHITE, stroke_width=5,
                      max_tip_length_to_length_ratio=0.08).set_z_index(1)
        arrow_label = tex(r"(4, 2)", font_size=32).move_to(np.array([0.85, 0.95, 0]))
        corner = np.array([2.0, -1.0, 0.0])
        leg_h = DashedLine(A_PT, corner, color=GREY_B, stroke_opacity=0.6)
        leg_v = DashedLine(corner, B_PT, color=GREY_B, stroke_opacity=0.6)
        leg_h_lab = tex("4", color=GREY_B, font_size=30).next_to(leg_h, DOWN, buff=0.15)
        leg_v_lab = tex("2", color=GREY_B, font_size=30).next_to(leg_v, RIGHT, buff=0.15)

        with self.beat("s3b2") as d:
            self.play(GrowArrow(arrow), run_time=0.25 * d)
            self.play(LaggedStart(Create(leg_h), FadeIn(leg_h_lab), Create(leg_v), FadeIn(leg_v_lab),
                                  lag_ratio=0.3), run_time=0.3 * d)
            self.play(FadeIn(arrow_label), run_time=0.2 * d)

        # ---------- s3b3: quarter turn ----------
        turn_label = body_text("quarter turn", font_size=28)
        swap_from = tex(r"(", r"4", r",", r"2", r")", font_size=44)
        swap_to = tex(r"(", r"-2", r",", r"4", r")", font_size=44, color=TEAL)
        swap_from.move_to(np.array([4.8, 1.6, 0]))
        swap_to.move_to(swap_from)
        turn_label.next_to(swap_to, UP, buff=0.25)
        swap_bg = BackgroundRectangle(VGroup(turn_label, swap_from, swap_to), color=BG,
                                      fill_opacity=1, buff=0.15)
        turned = arrow.copy()

        with self.beat("s3b3") as d:
            self.play(FadeOut(leg_h, leg_v, leg_h_lab, leg_v_lab), run_time=0.1 * d)
            self.play(FadeIn(swap_bg), FadeIn(turn_label), Write(swap_from), run_time=0.15 * d)
            self.play(TransformMatchingTex(swap_from, swap_to), run_time=0.2 * d)
            self.play(Rotate(turned, angle=PI / 2, about_point=M_PT), run_time=0.25 * d)
            self.play(turned.animate.set_color(TEAL), run_time=0.1 * d)

        # ---------- s3b4: the bisector ----------
        bisector = Line(np.array([-1.95, 3.9, 0]), np.array([1.95, -3.9, 0]), color=TEAL, stroke_width=4)
        right_angle = RightAngle(Line(M_PT, B_PT), Line(M_PT, P2_PT), length=0.25, color=PURPLE)

        with self.beat("s3b4") as d:
            self.play(Create(bisector), run_time=0.35 * d)
            self.play(Create(right_angle), run_time=0.15 * d)
            self.play(FadeOut(arrow, turned, arrow_label, swap_to, turn_label, swap_bg), run_time=0.2 * d)

        # ---------- s3b5: compass around A ----------
        circle_a = Arc(radius=R_BIG, start_angle=START_A, angle=SPAN_A, arc_center=A_PT,
                       color=BLUE, stroke_width=3)
        theta_a = ValueTracker(START_A)
        radius_a = sweeper(A_PT, theta_a, BLUE)
        radius_text = body_text("radius about 3.16", font_size=30)
        radius_text.move_to(np.array([5.0, -2.5, 0])).to_edge(RIGHT, buff=SAFE + 0.1)
        radius_group = backed(radius_text)

        with self.beat("s3b5") as d:
            self.play(bisector.animate.set_stroke(opacity=0.2), FadeOut(title_group), run_time=0.12 * d)
            self.play(Create(radius_a), run_time=0.1 * d)
            self.play(FadeIn(radius_group), run_time=0.15 * d)
            self.play(Create(circle_a), theta_a.animate.set_value(START_A + SPAN_A), run_time=0.45 * d)

        # ---------- s3b6: compass around B, crossings ----------
        circle_b = Arc(radius=R_BIG, start_angle=START_B, angle=SPAN_B, arc_center=B_PT,
                       color=GOLD, stroke_width=3)
        theta_b = ValueTracker(START_B)
        radius_b = sweeper(B_PT, theta_b, GOLD)
        dot_p = Dot(P_PT, radius=0.1, color=YELLOW).set_z_index(4)
        dot_p2 = Dot(P2_PT, radius=0.1, color=YELLOW).set_z_index(4)
        lab_p = tex(r"(1, -2)", color=YELLOW, font_size=30).move_to(np.array([1.95, -2.6, 0]))
        lab_p2 = tex(r"(-1, 2)", color=YELLOW, font_size=30).move_to(np.array([-1.95, 2.6, 0]))

        with self.beat("s3b6") as d:
            radius_a.clear_updaters()
            self.play(FadeOut(radius_a), Create(radius_b), run_time=0.07 * d)
            self.play(Create(circle_b), theta_b.animate.set_value(START_B + SPAN_B), run_time=0.4 * d)
            radius_b.clear_updaters()
            self.play(FadeOut(radius_b), run_time=0.05 * d)
            self.play(GrowFromCenter(dot_p), FadeIn(lab_p), run_time=0.12 * d)
            self.play(GrowFromCenter(dot_p2), FadeIn(lab_p2), run_time=0.12 * d)
            self.play(Indicate(VGroup(dot_p, dot_p2), color=YELLOW, scale_factor=1.8), run_time=0.08 * d)

        # ---------- s3b7: each crossing is a tie; line through them ----------
        radii = VGroup(
            Line(P_PT, A_PT, color=BLUE, stroke_width=4),
            Line(P_PT, B_PT, color=GOLD, stroke_width=4),
            Line(P2_PT, A_PT, color=BLUE, stroke_width=4),
            Line(P2_PT, B_PT, color=GOLD, stroke_width=4),
        )
        through = Line(P2_PT, P_PT, color=TEAL, stroke_width=5)

        with self.beat("s3b7") as d:
            self.play(LaggedStart(*[Create(r) for r in radii], lag_ratio=0.25), run_time=0.3 * d)
            self.play(FadeOut(radii), run_time=0.1 * d)
            self.play(Create(through), run_time=0.15 * d)
            self.play(bisector.animate.set_stroke(opacity=1), FadeOut(through), run_time=0.15 * d)

        # ---------- s3b8: too small a radius ----------
        too_small = body_text("too small: no crossing", font_size=30)
        too_small.move_to(np.array([5.0, -2.5, 0])).to_edge(RIGHT, buff=SAFE + 0.1)
        too_small_group = backed(too_small)
        small_a = Circle(radius=R_SMALL, color=BLUE, stroke_width=3).move_to(A_PT)
        small_b = Circle(radius=R_SMALL, color=GOLD, stroke_width=3).move_to(B_PT)

        with self.beat("s3b8") as d:
            self.play(FadeOut(radius_group), run_time=0.08 * d)
            self.play(Transform(circle_a, small_a), Transform(circle_b, small_b),
                      FadeOut(dot_p, dot_p2, lab_p, lab_p2), run_time=0.3 * d)
            self.play(FadeIn(too_small_group), run_time=0.12 * d)
            self.wait(0.15 * d)
            self.play(FadeOut(circle_a, circle_b, too_small_group), run_time=0.12 * d)
