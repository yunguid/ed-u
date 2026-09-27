from edscene import *
import math

OY = -0.5
XMAX = 6.4


def K(x, y):
    return np.array([x, y + OY, 0.0])


def clip_ray(start, direction, xmax, ymin, ymax):
    d = np.array(direction, dtype=float)
    d = d / np.linalg.norm(d)
    ts = []
    if d[0] > 1e-9:
        ts.append((xmax - start[0]) / d[0])
    if d[0] < -1e-9:
        ts.append((-xmax - start[0]) / d[0])
    if d[1] > 1e-9:
        ts.append((ymax - start[1]) / d[1])
    if d[1] < -1e-9:
        ts.append((ymin - start[1]) / d[1])
    return start + min(ts) * d


def circumcenter(a, b, c):
    ax, ay, bx, by, cx, cy = a[0], a[1], b[0], b[1], c[0], c[1]
    dd = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    sa, sb, sc = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (sa * (by - cy) + sb * (cy - ay) + sc * (ay - by)) / dd
    uy = (sa * (cx - bx) + sb * (ax - cx) + sc * (bx - ax)) / dd
    return np.array([ux, uy, 0.0])


def r_label(p0, p1, frac, side):
    pt = p0 + frac * (p1 - p0)
    return tex("r", color=GREY_B).scale(0.75).move_to(pt + 0.22 * side)


class S3Scene(EdScene):
    def construct(self):
        # ---------- the kite ----------
        A, B, C, D = K(-3, 1), K(0, 2), K(3, 1), K(0, 0)
        dA, dB, dC, dD = [Dot(p, radius=0.09, color=YELLOW).set_z_index(2) for p in (A, B, C, D)]
        dots = VGroup(dA, dB, dC, dD)
        lA = tex("A", color=YELLOW).next_to(dA, LEFT, buff=0.2)
        lB = tex("B", color=YELLOW).next_to(dB, UP, buff=0.2)
        lC = tex("C", color=YELLOW).next_to(dC, RIGHT, buff=0.2)
        lD = tex("D", color=YELLOW).next_to(dD, DOWN, buff=0.2)
        labs = VGroup(lA, lB, lC, lD)

        V1, V2 = K(-4 / 3, 1), K(4 / 3, 1)
        vor = VGroup(
            Line(V1, V2),
            Line(V1, clip_ray(V1, [-1, 3, 0], XMAX, -2.2, 2.2)),
            Line(V1, clip_ray(V1, [-1, -3, 0], XMAX, -2.2, 2.2)),
            Line(V2, clip_ray(V2, [1, 3, 0], XMAX, -2.2, 2.2)),
            Line(V2, clip_ray(V2, [1, -3, 0], XMAX, -2.2, 2.2)),
        ).set_stroke(BLUE, width=4)
        green = VGroup(Line(A, B), Line(B, D), Line(D, A), Line(B, C), Line(C, D)).set_stroke(GREEN, width=4)
        o1 = Dot(V1, radius=0.1, color=ORANGE).set_z_index(1)
        o2 = Dot(V2, radius=0.1, color=ORANGE).set_z_index(1)

        with self.beat("s3b1") as d:
            self.play(FadeIn(vor, green, o2, o1, dots, labs), run_time=0.2 * d)
            self.wait(0.1 * d)
            self.play(vor.animate.set_stroke(opacity=0.4), green.animate.set_stroke(opacity=0.4),
                      dots.animate.set_opacity(0.4), labs.animate.set_opacity(0.4),
                      o2.animate.set_opacity(0.4), run_time=0.25 * d)
            self.play(Flash(o1, color=ORANGE), Indicate(o1, color=ORANGE, scale_factor=1.8), run_time=0.25 * d)

        radii = VGroup(Line(V1, A), Line(V1, B), Line(V1, D)).set_stroke(GREY_B, width=3)
        rlabs = VGroup(
            r_label(V1, A, 0.3, UP),
            r_label(V1, B, 0.55, np.array([0.6, -0.8, 0])),
            r_label(V1, D, 0.55, np.array([0.6, 0.8, 0])),
        )
        circ1 = Circle(radius=5 / 3, color=ORANGE, stroke_width=4).move_to(V1)

        with self.beat("s3b2") as d:
            self.play(LaggedStart(*[Create(s) for s in radii], lag_ratio=0.25),
                      VGroup(dA, dB, dD, lA, lB, lD).animate.set_opacity(1), run_time=0.3 * d)
            self.play(FadeIn(rlabs), run_time=0.1 * d)
            self.play(Create(circ1), run_time=0.35 * d)

        lab_cc = body_text("circumcircle", font_size=28, color=GREY_B)
        lab_cc.next_to(circ1.point_at_angle(3 * PI / 4), UL, buff=0.1)
        lab_cen = body_text("circumcenter", font_size=28, color=GREY_B)
        lab_cen.next_to(circ1, LEFT, buff=0.3).shift(0.8 * DOWN)
        arr_cen = Arrow(lab_cen.get_right(), o1.get_center(), buff=0.15, color=GREY_B,
                        stroke_width=3, max_tip_length_to_length_ratio=0.12)

        with self.beat("s3b3") as d:
            self.play(FadeOut(radii, rlabs), Write(lab_cc), run_time=0.3 * d)
            self.play(Write(lab_cen), GrowArrow(arr_cen), run_time=0.3 * d)
            self.play(Indicate(o1, color=ORANGE, scale_factor=1.6), run_time=0.2 * d)

        X = K(-1.8, 0.5)
        xdot = Dot(X, radius=0.09, color=RED).set_z_index(2)
        xlab = body_text("X?", font_size=28, color=RED).next_to(xdot, DOWN, buff=0.15)
        red_seg = Line(V1, X, color=RED, stroke_width=5)
        grey_seg = Line(V1, A, color=GREY_B, stroke_width=3)
        grey_r = r_label(V1, A, 0.3, UP)

        with self.beat("s3b4") as d:
            self.play(FadeOut(lab_cc, lab_cen, arr_cen), run_time=0.12 * d)
            self.play(FadeIn(xdot, scale=0.5), FadeIn(xlab), run_time=0.2 * d)
            self.play(Create(red_seg), run_time=0.18 * d)
            self.play(Create(grey_seg), FadeIn(grey_r), run_time=0.2 * d)

        l1 = body_text("closer to X", font_size=28, color=GREY_B)
        l2 = body_text("corner of A, B, D", font_size=28, color=GREY_B)
        lgrp = VGroup(l1, l2).arrange(DOWN, buff=0.35)
        fit_width(lgrp, 3.2)
        lgrp.next_to(circ1.point_at_angle(5 * PI / 4), DL, buff=0.1)
        cross = VGroup(
            Line(l2.get_corner(UL), l2.get_corner(DR)),
            Line(l2.get_corner(DL), l2.get_corner(UR)),
        ).set_stroke(GREY_B, width=4)

        with self.beat("s3b5") as d:
            self.play(Write(l1), run_time=0.2 * d)
            self.play(FadeIn(l2), run_time=0.15 * d)
            self.play(Create(cross), run_time=0.15 * d)
            self.wait(0.1 * d)
            self.play(FadeOut(xdot, xlab, red_seg, grey_seg, grey_r, l1, l2, cross), run_time=0.2 * d)

        title = title_text("Empty circumcircle property")
        circ2 = Circle(radius=5 / 3, color=ORANGE, stroke_width=4).move_to(V2)
        caption = body_text("no seed inside any circumcircle", font_size=30)
        to_region(caption, "bottom")

        with self.beat("s3b6") as d:
            self.play(Write(title), run_time=0.2 * d)
            self.play(Create(circ2), dots.animate.set_opacity(1), labs.animate.set_opacity(1),
                      green.animate.set_stroke(opacity=1), o2.animate.set_opacity(1), run_time=0.3 * d)
            self.play(Write(caption), run_time=0.2 * d)

        diag = DashedLine(A, C, color=GREY_B)
        tri_abc = Polygon(A, B, C, stroke_width=0, fill_color=RED, fill_opacity=0.25)
        red_arc = Arc(radius=5, start_angle=0, angle=PI, arc_center=K(0, -3), color=RED, stroke_width=4)

        with self.beat("s3b7") as d:
            self.play(FadeOut(caption), circ1.animate.set_stroke(opacity=0.3),
                      circ2.animate.set_stroke(opacity=0.3), o1.animate.set_opacity(0.3),
                      o2.animate.set_opacity(0.3), vor.animate.set_stroke(opacity=0.2),
                      green.animate.set_stroke(opacity=0.5), run_time=0.15 * d)
            self.play(Create(diag), FadeIn(tri_abc), run_time=0.2 * d)
            self.play(Create(red_arc), run_time=0.25 * d)
            self.play(Indicate(dD, color=RED, scale_factor=2), run_time=0.2 * d)

        lo = body_text("outside triangle", font_size=28, color=GREY_B)
        li = body_text("inside circle", font_size=28, color=GREY_B)
        lrow = VGroup(lo, li).arrange(RIGHT, buff=2.0)
        to_region(lrow, "bottom")
        a_lo = Arrow(lo.get_top(), dD.get_center(), buff=0.3, color=GREY_B, stroke_width=3,
                     max_tip_length_to_length_ratio=0.1)
        a_li = Arrow(li.get_top(), dD.get_center(), buff=0.3, color=GREY_B, stroke_width=3,
                     max_tip_length_to_length_ratio=0.1)
        # small pulse disc kept clear of the D label below the dot
        pulse = Circle(radius=0.2, stroke_width=0, fill_color=RED, fill_opacity=0.35).move_to(D)

        with self.beat("s3b8") as d:
            self.play(FadeIn(lo), GrowArrow(a_lo), run_time=0.15 * d)
            self.play(FadeIn(li), GrowArrow(a_li), run_time=0.15 * d)
            self.play(FadeIn(pulse, scale=0.5), run_time=0.12 * d)
            self.play(FadeOut(pulse), Indicate(dD, color=RED, scale_factor=1.8), run_time=0.15 * d)
            self.wait(0.1 * d)
            self.play(FadeOut(tri_abc, red_arc, lo, li, a_lo, a_li, diag), run_time=0.15 * d)

        # ---------- the seven-seed wheel ----------
        c0 = np.array([0.0, 0.0, 0.0])
        angs = [95, 150, 215, 270, 330, 30]
        rads = [2.0, 2.3, 2.1, 1.9, 2.2, 2.0]
        pts = [r * np.array([math.cos(math.radians(a)), math.sin(math.radians(a)), 0.0])
               for a, r in zip(angs, rads)]
        n = len(pts)
        wseeds = VGroup(*[Dot(p, radius=0.09, color=YELLOW) for p in [c0] + pts]).set_z_index(2)
        wgreen = VGroup(
            *[Line(c0, pts[i]) for i in range(n)],
            *[Line(pts[i], pts[(i + 1) % n]) for i in range(n)],
        ).set_stroke(GREEN, width=4)
        ccs = [circumcenter(c0, pts[i], pts[(i + 1) % n]) for i in range(n)]
        cdots = VGroup(*[Dot(p, radius=0.09, color=ORANGE) for p in ccs]).set_z_index(1)
        hexsegs = VGroup(*[Line(ccs[i - 1], ccs[i]) for i in range(n)]).set_stroke(BLUE, width=4)
        rays = VGroup()
        for i in range(n):
            p, q = pts[i], pts[(i + 1) % n]
            e = q - p
            nrm = np.array([-e[1], e[0], 0.0])
            if np.dot(nrm, (p + q) / 2 - c0) < 0:
                nrm = -nrm
            rays.add(Line(ccs[i], clip_ray(ccs[i], nrm, XMAX, -3.3, 3.3)))
        rays.set_stroke(BLUE, width=4)

        with self.beat("s3b9") as d:
            self.clear_stage(run_time=0.1 * d)
            self.play(FadeIn(wgreen, wseeds), run_time=0.15 * d)
            self.play(LaggedStart(*[FadeIn(m, scale=0.5) for m in cdots], lag_ratio=0.2), run_time=0.2 * d)
            self.play(LaggedStart(*[Create(s) for s in hexsegs], lag_ratio=0.2), run_time=0.3 * d)

        with self.beat("s3b10") as d:
            self.play(LaggedStart(*[Create(r) for r in rays], lag_ratio=0.15), run_time=0.5 * d)
            self.play(Indicate(VGroup(hexsegs, rays), color=BLUE, scale_factor=1.02), run_time=0.2 * d)

        # ---------- obtuse inset ----------
        s = 1.5
        P1, P2, P3 = s * np.array([-1, 0, 0.0]), s * np.array([1, 0, 0.0]), s * np.array([0, 0.4, 0.0])
        otri = Polygon(P1, P2, P3, color=GREEN, stroke_width=4)
        ocorners = VGroup(*[Dot(p, radius=0.07, color=YELLOW) for p in (P1, P2, P3)])
        occ = s * np.array([0, -1.05, 0.0])
        ocirc = Circle(radius=s * math.sqrt(1 + 1.05 ** 2), color=ORANGE, stroke_width=4).move_to(occ)
        occ_dot = Dot(occ, radius=0.09, color=ORANGE)
        occ_lab = body_text("circumcenter", font_size=30, color=GREY_B).next_to(occ_dot, DOWN, buff=0.2)
        cent = Dot((P1 + P2 + P3) / 3, radius=0.07, color=GREY_B)
        cent_lab = body_text("centroid", font_size=30, color=GREY_B).next_to(P3, UR, buff=0.25)
        cent_arr = Arrow(cent_lab.get_corner(DL), cent.get_center(), buff=0.08, color=GREY_B,
                         stroke_width=3, max_tip_length_to_length_ratio=0.2)
        inset = VGroup(ocirc, otri, ocorners, occ_dot, occ_lab, cent, cent_lab, cent_arr)
        to_region(inset, "right")
        panel = SurroundingRectangle(inset, buff=0.2, color=GREY_B, fill_color=BG, fill_opacity=1)
        panel.set_z_index(3)
        inset.set_z_index(4)

        with self.beat("s3b11") as d:
            self.play(wgreen.animate.set_stroke(opacity=0.2), hexsegs.animate.set_stroke(opacity=0.2),
                      rays.animate.set_stroke(opacity=0.2), wseeds.animate.set_opacity(0.2),
                      cdots.animate.set_opacity(0.2), run_time=0.12 * d)
            self.play(FadeIn(panel), run_time=0.1 * d)
            self.play(Create(otri), FadeIn(ocorners), run_time=0.15 * d)
            self.play(FadeIn(cent), FadeIn(cent_lab), GrowArrow(cent_arr), run_time=0.15 * d)
            self.play(Create(ocirc), FadeIn(occ_dot, scale=0.5), run_time=0.2 * d)
            self.play(Write(occ_lab), run_time=0.1 * d)
