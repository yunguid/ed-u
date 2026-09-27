from edscene import *
import numpy as np
import math


def circumcenter(a, b, c):
    ax, ay = a
    bx, by = b
    cx, cy = c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return np.array([ux, uy])


def clip_ray(o, v, box):
    o = np.array(o, dtype=float)
    v = np.array(v, dtype=float)
    ts = []
    bounds = [(box[0], box[1]), (box[2], box[3])]
    for k in range(2):
        lo, hi = bounds[k]
        if v[k] > 1e-9:
            ts.append((hi - o[k]) / v[k])
        elif v[k] < -1e-9:
            ts.append((lo - o[k]) / v[k])
    return o + min(ts) * v


class S2Scene(EdScene):
    def construct(self):
        title = title_text("Delaunay triangulation")
        caption = body_text("join seeds whose cells share an edge", font_size=28, color=GREY_B)
        to_region(caption, "bottom")

        # ---------------- Kite diagram (diagram coords -> screen) ----------------
        ks = 0.9

        def K(p):
            return np.array([ks * p[0], ks * (p[1] - 1), 0.0])

        kA, kB, kC, kD = (-3, 1), (0, 2), (3, 1), (0, 0)
        kpts = [kA, kB, kC, kD]
        kdots = VGroup(*[Dot(K(p), radius=0.09, color=YELLOW) for p in kpts]).set_z_index(4)
        names = ["A", "B", "C", "D"]
        dirs = [LEFT, UP, RIGHT, DOWN]
        klabels = VGroup(*[
            tex(names[i], color=YELLOW).scale(0.9).next_to(kdots[i], dirs[i], buff=0.15)
            for i in range(4)
        ]).set_z_index(4)
        outline = Polygon(K(kA), K(kB), K(kC), K(kD), color=GREY_B, stroke_width=3).set_z_index(1)
        ac = DashedLine(K(kA), K(kC), color=GREY_B).set_z_index(1)
        bd = DashedLine(K(kB), K(kD), color=GREY_B).set_z_index(1)

        with self.beat("s2b1") as d:
            self.play(Write(title), run_time=0.15 * d)
            self.play(LaggedStart(*[GrowFromCenter(m) for m in kdots],
                                  *[FadeIn(m) for m in klabels], lag_ratio=0.15), run_time=0.2 * d)
            self.play(Create(outline), Create(ac), Create(bd), run_time=0.2 * d)
            self.play(FadeIn(caption, shift=0.2 * UP), run_time=0.15 * d)

        q_ac = body_text("A and C?", font_size=26, color=GREY_B).next_to(klabels[2], RIGHT, buff=0.3)
        q_bd = body_text("B and D?", font_size=26, color=GREY_B).next_to(klabels[3], DOWN, buff=0.2)

        with self.beat("s2b2") as d:
            self.play(Indicate(ac, color=HIGHLIGHT, scale_factor=1.0), FadeIn(q_ac, shift=0.2 * LEFT),
                      run_time=0.25 * d)
            self.play(Indicate(bd, color=HIGHLIGHT, scale_factor=1.0), FadeIn(q_bd, shift=0.2 * UP),
                      run_time=0.25 * d)

        # Voronoi diagram of the kite
        kbox = (-4.5, 4.5, -1.4, 3.4)
        vL, vR = (-4 / 3, 1), (4 / 3, 1)
        lu = clip_ray(vL, (-1, 3), kbox)
        ld = clip_ray(vL, (-1, -3), kbox)
        ru = clip_ray(vR, (1, 3), kbox)
        rd = clip_ray(vR, (1, -3), kbox)
        seg = Line(K(vL), K(vR), color=BLUE, stroke_width=5).set_z_index(2)
        rays = VGroup(Line(K(vL), K(lu)), Line(K(vL), K(ld)), Line(K(vR), K(ru)), Line(K(vR), K(rd)))
        rays.set_stroke(BLUE, width=4).set_z_index(2)
        frame_k = Polygon(K((kbox[0], kbox[2])), K((kbox[1], kbox[2])), K((kbox[1], kbox[3])),
                          K((kbox[0], kbox[3])), color=GREY_B, stroke_width=2, stroke_opacity=0.5)
        cells = VGroup(
            Polygon(K(vL), K(lu), K((kbox[0], kbox[3])), K((kbox[0], kbox[2])), K(ld)),
            Polygon(K(vL), K(vR), K(ru), K(lu)),
            Polygon(K(vR), K(ru), K((kbox[1], kbox[3])), K((kbox[1], kbox[2])), K(rd)),
            Polygon(K(vL), K(vR), K(rd), K(ld)),
        )
        cells.set_stroke(width=0).set_fill(YELLOW, opacity=0.1).set_z_index(-2)

        with self.beat("s2b3") as d:
            self.play(FadeOut(q_ac, q_bd), run_time=0.1 * d)
            self.play(FadeIn(cells), Create(frame_k), Create(seg), Create(rays), run_time=0.35 * d)
            self.play(Indicate(seg, color=HIGHLIGHT, scale_factor=1.0), run_time=0.2 * d)
            self.play(seg.animate(rate_func=there_and_back).set_stroke(width=10), run_time=0.15 * d)

        bd_solid = Line(K(kB), K(kD), color=GREEN, stroke_width=5).set_z_index(3)
        tri_abd = Polygon(K(kA), K(kB), K(kD)).set_stroke(width=0).set_fill(GREEN, 0.2).set_z_index(-1)
        tri_cbd = Polygon(K(kC), K(kB), K(kD)).set_stroke(width=0).set_fill(GREEN, 0.2).set_z_index(-1)

        with self.beat("s2b4") as d:
            self.play(ReplacementTransform(bd, bd_solid), FadeOut(ac), run_time=0.3 * d)
            self.play(outline.animate.set_stroke(color=GREEN, width=4), run_time=0.2 * d)
            self.play(FadeIn(tri_abd), FadeIn(tri_cbd), run_time=0.25 * d)

        od_l = Dot(K(vL), radius=0.1, color=ORANGE).set_z_index(5)
        od_r = Dot(K(vR), radius=0.1, color=ORANGE).set_z_index(5)
        meet_lbl = body_text("three cells meet", font_size=26, color=GREY_B)
        meet_lbl.next_to(K((kbox[0], 2.6)), LEFT, buff=0.15)
        meet_arrow = Arrow(meet_lbl.get_bottom(), od_l.get_center(), buff=0.15, color=GREY_B,
                           stroke_width=3, max_tip_length_to_length_ratio=0.08)

        with self.beat("s2b5") as d:
            self.play(GrowFromCenter(od_l), GrowFromCenter(od_r), run_time=0.15 * d)
            self.play(Indicate(od_l, color=ORANGE, scale_factor=1.8),
                      tri_abd.animate(rate_func=there_and_back).set_fill(opacity=0.55),
                      FadeIn(meet_lbl), GrowArrow(meet_arrow), run_time=0.3 * d)
            self.play(Indicate(od_r, color=ORANGE, scale_factor=1.8),
                      tri_cbd.animate(rate_func=there_and_back).set_fill(opacity=0.55),
                      run_time=0.3 * d)

        kite_all = VGroup(frame_k, cells, rays, seg, outline, bd_solid, tri_abd, tri_cbd,
                          kdots, klabels, od_l, od_r)
        kite_target = kite_all.copy()
        to_region(kite_target, "left")

        circ = Circle(radius=1.0, color=GREY_B, stroke_width=3)
        sq_dots = VGroup(*[
            Dot(np.array([math.cos(ang), math.sin(ang), 0.0]), radius=0.08, color=YELLOW)
            for ang in (PI / 4, 3 * PI / 4, 5 * PI / 4, 7 * PI / 4)
        ])
        cross = VGroup(Line(1.4 * LEFT, 1.4 * RIGHT), Line(1.4 * UP, 1.4 * DOWN)).set_stroke(BLUE, width=4)
        inset_pic = VGroup(cross, circ, sq_dots)
        tie_lbl = body_text("tie: four on a circle", font_size=26, color=GREY_B)
        tie_lbl.next_to(inset_pic, DOWN, buff=0.3)
        inset_box = SurroundingRectangle(VGroup(inset_pic, tie_lbl), color=GREY_B, buff=0.25,
                                         stroke_width=2)
        inset = VGroup(inset_box, inset_pic, tie_lbl)
        to_region(inset, "right")

        with self.beat("s2b6") as d:
            self.play(FadeOut(meet_lbl, meet_arrow), Transform(kite_all, kite_target), run_time=0.15 * d)
            self.play(FadeIn(inset), run_time=0.15 * d)
            self.wait(0.3 * d)
            self.play(FadeOut(inset), run_time=0.12 * d)

        # ---------------- Seven seeds ----------------
        s7 = 0.733

        def M(p):
            return np.array([s7 * p[0], s7 * p[1], 0.0])

        c0 = np.array([0.2, -0.1])
        P = [np.array(p) for p in [(3.0, 0.3), (1.5, 2.6), (-1.6, 2.4), (-3.0, -0.2),
                                   (-1.4, -2.6), (1.7, -2.5)]]
        box7 = (-4.2, 4.2, -3.0, 3.0)
        V = [circumcenter(c0, P[i], P[(i + 1) % 6]) for i in range(6)]

        c_dot = Dot(M(c0), radius=0.09, color=YELLOW)
        p_dots = VGroup(*[Dot(M(p), radius=0.09, color=YELLOW) for p in P])
        seeds7 = VGroup(c_dot, p_dots).set_z_index(4)
        frame7 = Polygon(M((box7[0], box7[2])), M((box7[1], box7[2])), M((box7[1], box7[3])),
                         M((box7[0], box7[3])), color=GREY_B, stroke_width=2, stroke_opacity=0.5)

        spoke_ridges, spoke_edges, rim_ridges, rim_edges = [], [], [], []
        for i in range(6):
            spoke_ridges.append(Line(M(V[i - 1]), M(V[i]), color=BLUE, stroke_width=4).set_z_index(1))
            spoke_edges.append(Line(M(c0), M(P[i]), color=GREEN, stroke_width=4).set_z_index(2))
            e = P[(i + 1) % 6] - P[i]
            normal = np.array([e[1], -e[0]])
            end = clip_ray(V[i], normal, box7)
            rim_ridges.append(Line(M(V[i]), M(end), color=BLUE, stroke_width=4).set_z_index(1))
            rim_edges.append(Line(M(P[i]), M(P[(i + 1) % 6]), color=GREEN, stroke_width=4).set_z_index(2))
        vor7 = VGroup(*spoke_ridges, *rim_ridges)
        green_all = VGroup(*spoke_edges, *rim_edges)

        with self.beat("s2b7") as d:
            self.clear_stage(title, caption, run_time=0.1 * d)
            self.play(FadeIn(frame7), FadeIn(vor7), FadeIn(seeds7), run_time=0.15 * d)
            for i in range(6):
                for ridge, edge in ((spoke_ridges[i], spoke_edges[i]), (rim_ridges[i], rim_edges[i])):
                    self.play(LaggedStart(Indicate(ridge, color=HIGHLIGHT, scale_factor=1.0),
                                          Create(edge), lag_ratio=0.5), run_time=0.05 * d)

        # c - P3 edge and its ridge
        k3 = 2
        c_lbl = tex("c", color=YELLOW).scale(0.8).next_to(c_dot, DOWN, buff=0.12).set_z_index(4)
        # Label P3 to its left, below the frame's top edge, clear of the frame polygon
        p3_lbl = tex("P_3", color=YELLOW).scale(0.8).next_to(p_dots[k3], LEFT, buff=0.15).set_z_index(4)
        u2 = V[k3] - V[k3 - 1]
        u2 = u2 / np.linalg.norm(u2)
        bis = DashedLine(M(V[k3 - 1] - 0.8 * u2), M(V[k3] + 0.8 * u2), color=GREY_B,
                         stroke_width=3).set_z_index(3)
        mid = (c0 + P[k3]) / 2
        e3 = P[k3] - c0
        e3 = e3 / np.linalg.norm(e3)
        ev = np.array([e3[0], e3[1], 0.0])
        uv = np.array([u2[0], u2[1], 0.0])
        a = 0.2
        m0 = M(mid)
        right_mark = VMobject(color=GREY_B, stroke_width=3)
        right_mark.set_points_as_corners([m0 + a * ev, m0 + a * ev + a * uv, m0 + a * uv])
        right_mark.set_z_index(3)

        with self.beat("s2b8") as d:
            self.play(green_all.animate(rate_func=there_and_back).set_stroke(width=8), run_time=0.15 * d)
            self.play(FadeIn(c_lbl), FadeIn(p3_lbl), run_time=0.1 * d)
            self.play(Indicate(spoke_edges[k3], color=HIGHLIGHT, scale_factor=1.0),
                      Indicate(spoke_ridges[k3], color=HIGHLIGHT, scale_factor=1.0), run_time=0.15 * d)
            self.play(Create(bis), run_time=0.2 * d)
            self.play(Create(right_mark), run_time=0.12 * d)

        vdots = VGroup(*[Dot(M(v), radius=0.09, color=ORANGE) for v in V]).set_z_index(5)
        tri_fills = VGroup(*[
            Polygon(M(c0), M(P[i]), M(P[(i + 1) % 6])).set_stroke(width=0).set_fill(GREEN, 0.2)
            for i in range(6)
        ]).set_z_index(-1)
        new_caption = tex(r"\text{edge} \leftrightarrow \text{edge},\quad "
                          r"\text{corner} \leftrightarrow \text{triangle}", color=GREY_B)
        new_caption.scale(0.8)
        to_region(new_caption, "bottom")

        with self.beat("s2b9") as d:
            self.play(FadeOut(bis, right_mark),
                      LaggedStart(*[GrowFromCenter(v) for v in vdots], lag_ratio=0.15), run_time=0.15 * d)
            for i in range(6):
                self.play(FadeIn(tri_fills[i]), Indicate(vdots[i], color=ORANGE, scale_factor=1.8),
                          run_time=0.09 * d)
            self.play(FadeOut(caption), FadeIn(new_caption), run_time=0.1 * d)
