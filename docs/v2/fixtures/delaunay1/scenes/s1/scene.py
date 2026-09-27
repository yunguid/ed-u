from edscene import *
import numpy as np
import math


def circumcenter(a, b, c):
    ax, ay = a[0], a[1]
    bx, by = b[0], b[1]
    cx, cy = c[0], c[1]
    dd = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)) / dd
    uy = ((ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)) / dd
    return np.array([ux, uy, 0.0])


def clip_segment(p, q, xmin, xmax, ymin, ymax):
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for pk, qk in ((-dx, p[0] - xmin), (dx, xmax - p[0]), (-dy, p[1] - ymin), (dy, ymax - p[1])):
        if abs(pk) < 1e-12:
            if qk < 0:
                return None
        else:
            t = qk / pk
            if pk < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
    if t0 >= t1:
        return None
    dvec = q - p
    return p + t0 * dvec, p + t1 * dvec


class S1Scene(EdScene):
    def construct(self):
        # ---------- seven pins ----------
        S = 0.85
        raw = [(0.2, 0.1), (4.0, 1.0), (1.2, 2.7), (-2.4, 2.2), (-3.6, -0.3), (-1.6, -2.7), (2.6, -2.3)]
        P = [S * np.array([x, y, 0.0]) for x, y in raw]  # P[0] = c, P[1..6] = hull

        title = title_text("Which triangles?")
        dots7 = VGroup(*[Dot(p, radius=0.09, color=YELLOW) for p in P])
        dots7.set_z_index(2)

        hull_edges = [(1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 1)]
        v1_pairs = hull_edges + [(0, 1), (0, 2), (0, 3), (0, 4), (0, 5), (0, 6)]
        v2_pairs = hull_edges + [(0, 1), (1, 3), (0, 3), (0, 4), (4, 6), (0, 6)]
        # Version 3 edge list (kept for s4b6 and s4b9):
        v3_pairs = hull_edges + [(0, 1), (1, 3), (1, 4), (0, 4), (4, 6), (0, 6)]

        def make_edges(pairs):
            return VGroup(*[Line(P[a], P[b], color=GREY_B, stroke_width=3) for a, b in pairs])

        edges = make_edges(v1_pairs)
        v2 = make_edges(v2_pairs)
        v3 = make_edges(v3_pairs)

        with self.beat("s1b1") as d:
            self.play(Write(title), run_time=0.08 * d)
            self.play(LaggedStart(*[FadeIn(dt, scale=0.5) for dt in dots7], lag_ratio=0.3), run_time=0.18 * d)
            self.play(LaggedStart(*[Create(e) for e in edges], lag_ratio=0.1), run_time=0.14 * d)
            self.wait(0.12 * d)
            self.play(Transform(edges, v2), run_time=0.1 * d)
            self.wait(0.12 * d)
            self.play(Transform(edges, v3), run_time=0.1 * d)

        # ---------- Voronoi diagram (wheel Delaunay -> circumcenters) ----------
        box = (-6.4, 6.4, -2.5, 2.5)
        c = P[0]
        cc = {}
        for k in range(1, 7):
            cc[k] = circumcenter(c, P[k], P[k % 6 + 1])
        vor_segs = []
        for k in range(1, 7):
            prev = 6 if k == 1 else k - 1
            seg = clip_segment(cc[prev], cc[k], *box)
            if seg is not None:
                vor_segs.append(seg)
        for k in range(1, 7):
            a, b = P[k], P[k % 6 + 1]
            e = b - a
            n = np.array([-e[1], e[0], 0.0])
            n = n / np.linalg.norm(n)
            if np.dot(n, (a + b) / 2 - c) < 0:
                n = -n
            seg = clip_segment(cc[k], cc[k] + 30 * n, *box)
            if seg is not None:
                vor_segs.append(seg)
        voronoi = VGroup(*[Line(s0, s1, color=BLUE, stroke_width=3) for s0, s1 in vor_segs])

        qmark = tex(r"?", color=GREY_B).scale(1.3)
        to_region(qmark, "bottom")

        with self.beat("s1b2") as d:
            self.play(FadeOut(edges), run_time=0.1 * d)
            self.play(FadeIn(voronoi), run_time=0.2 * d)
            self.play(Write(qmark), run_time=0.1 * d)
            self.wait(0.25 * d)
            self.play(voronoi.animate.set_stroke(opacity=0.3), run_time=0.12 * d)

        # ---------- four-seed kite ----------
        def K(x, y):
            return np.array([x, y - 1.0, 0.0])

        A, B, C, D = K(-3, 1), K(0, 2), K(3, 1), K(0, 0)
        kdots = VGroup(*[Dot(p, radius=0.1, color=YELLOW) for p in (A, B, C, D)]).set_z_index(2)
        klabels = VGroup(
            tex("A", color=YELLOW).next_to(A, LEFT, buff=0.2),
            tex("B", color=YELLOW).next_to(B, UP, buff=0.2),
            tex("C", color=YELLOW).next_to(C, RIGHT, buff=0.2),
            tex("D", color=YELLOW).next_to(D, DOWN, buff=0.2),
        ).set_z_index(2)
        outline = VGroup(*[Line(p, q, color=GREY_B, stroke_width=3)
                           for p, q in ((A, B), (B, C), (C, D), (D, A))])
        dash_ac = DashedLine(A, C, color=GREY_B)
        dash_bd = DashedLine(B, D, color=GREY_B)

        with self.beat("s1b3") as d:
            self.clear_stage(title, run_time=0.08 * d)
            self.play(LaggedStart(*[AnimationGroup(FadeIn(dt, scale=0.5), Write(lb))
                                    for dt, lb in zip(kdots, klabels)], lag_ratio=0.3), run_time=0.2 * d)
            self.play(Create(outline), run_time=0.2 * d)
            self.wait(0.12 * d)
            self.play(Create(dash_ac), Create(dash_bd), run_time=0.15 * d)

        # ---------- long diagonal A-C: slivers ----------
        solid_ac = Line(A, C, color=GREY_B, stroke_width=3)
        fill_1 = Polygon(A, B, C, stroke_width=0, fill_color=RED, fill_opacity=0.25).set_z_index(-1)
        fill_2 = Polygon(A, D, C, stroke_width=0, fill_color=RED, fill_opacity=0.25).set_z_index(-1)
        t = math.atan2(1, 3)
        arc_a = Arc(radius=0.9, start_angle=0, angle=t, arc_center=A, color=GREY_B)
        arc_c = Arc(radius=0.9, start_angle=PI - t, angle=t, arc_center=C, color=GREY_B)
        lab18 = tex(r"18.4^\circ", color=GREY_B).scale(0.7).next_to(arc_a, UP, buff=0.15)

        read_txt = body_text("smallest angle", font_size=28, color=GREY_B)
        read_val = tex(r"18.4^\circ", color=GREY_B)
        readout = VGroup(read_txt, read_val).arrange(DOWN, buff=0.2)
        to_region(readout, "right").to_edge(RIGHT, buff=SAFE + 0.2)

        with self.beat("s1b4") as d:
            self.play(FadeOut(dash_ac), FadeIn(solid_ac), FadeOut(dash_bd), run_time=0.15 * d)
            self.play(FadeIn(fill_1), FadeIn(fill_2), run_time=0.15 * d)
            self.play(Create(arc_a), Create(arc_c), Write(lab18), run_time=0.15 * d)
            self.play(FadeIn(readout), run_time=0.12 * d)

        # ---------- short diagonal B-D ----------
        kite_copy = VGroup(fill_1, fill_2, outline, solid_ac, kdots).copy()
        solid_bd = Line(B, D, color=GREY_B, stroke_width=3)
        gfill_1 = Polygon(A, B, D, stroke_width=0, fill_color=GREY_B, fill_opacity=0.25).set_z_index(-1)
        gfill_2 = Polygon(C, D, B, stroke_width=0, fill_color=GREY_B, fill_opacity=0.25).set_z_index(-1)
        arc_abd = Arc(radius=0.9, start_angle=-t, angle=2 * t, arc_center=A, color=GREY_B)
        lab37 = tex(r"36.9^\circ", color=GREY_B).scale(0.7).next_to(arc_abd, UP, buff=0.15)
        read_val2 = tex(r"36.9^\circ", color=GREY_B).move_to(read_val)

        with self.beat("s1b5") as d:
            self.add(kite_copy)
            self.play(kite_copy.animate.scale(0.4).to_edge(LEFT, buff=SAFE + 0.2),
                      FadeOut(arc_a, arc_c, lab18), run_time=0.2 * d)
            self.play(Transform(solid_ac, solid_bd), Transform(fill_1, gfill_1),
                      Transform(fill_2, gfill_2), run_time=0.25 * d)
            self.play(Create(arc_abd), Write(lab37), run_time=0.12 * d)
            self.play(ReplacementTransform(read_val, read_val2), run_time=0.12 * d)

        # ---------- slivers matter ----------
        sliver = body_text("sliver", font_size=28, color=GREY_B).next_to(kite_copy, DOWN, buff=0.3)
        caption = body_text("any triangulation works", font_size=30, color=GREY_B)
        to_region(caption, "bottom")
        strike = Line(caption.get_left() + 0.1 * LEFT, caption.get_right() + 0.1 * RIGHT,
                      color=GREY_B, stroke_width=4)

        with self.beat("s1b6") as d:
            self.play(Write(caption), run_time=0.12 * d)
            self.wait(0.2 * d)
            self.play(Create(strike), run_time=0.1 * d)
            self.wait(0.08 * d)
            self.play(FadeIn(sliver, shift=0.2 * UP), run_time=0.1 * d)
            self.play(Indicate(VGroup(kite_copy[0], kite_copy[1]), color=RED, scale_factor=1.2),
                      run_time=0.15 * d)

        # ---------- back to the question ----------
        title2 = title_text("Voronoi to triangles")

        with self.beat("s1b7") as d:
            self.play(FadeOut(kite_copy, sliver, readout[0], read_val2, caption, strike, arc_abd, lab37),
                      run_time=0.2 * d)
            self.play(FadeOut(fill_1, fill_2, solid_ac), FadeIn(dash_ac), FadeIn(dash_bd), run_time=0.25 * d)
            self.play(ReplacementTransform(title, title2), run_time=0.2 * d)
