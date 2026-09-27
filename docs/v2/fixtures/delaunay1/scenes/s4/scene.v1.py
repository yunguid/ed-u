from edscene import *
import math

# Seven seeds: index 0 is the center seed c, 1..6 are P1..P6 around it.
SEEDS = np.array([[0.1, -0.15], [-2.5, 0.0], [-1.3, 2.0], [1.3, 2.1],
                  [2.5, 0.1], [1.2, -2.0], [-1.3, -1.9]])
# Most-flipped triangulation: contains the flat triangle c, P1, P4.
INIT_TRIS = [(0, 1, 4), (1, 2, 3), (1, 3, 4), (1, 0, 6), (0, 4, 6), (4, 5, 6)]


def angle_at(P, v, a, b):
    u = P[a] - P[v]
    w = P[b] - P[v]
    c = float(np.dot(u, w) / (np.linalg.norm(u) * np.linalg.norm(w)))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def edge_map(tris):
    em = {}
    for t in tris:
        for k in range(3):
            a, b, o = t[k], t[(k + 1) % 3], t[(k + 2) % 3]
            em.setdefault((min(a, b), max(a, b)), []).append((o, t))
    return em


def edge_list(tris):
    return sorted(edge_map(tris).keys())


def lawson(P, tris):
    tris = [tuple(t) for t in tris]
    flips = []
    for _ in range(50):
        best, best_sum = None, 180.0 + 1e-6
        for (a, b), items in edge_map(tris).items():
            if len(items) != 2:
                continue
            o1, o2 = items[0][0], items[1][0]
            s = angle_at(P, o1, a, b) + angle_at(P, o2, a, b)
            if s > best_sum:
                best, best_sum = (a, b, o1, o2), s
        if best is None:
            break
        a, b, o1, o2 = best
        tris = [t for t in tris if not (a in t and b in t)]
        tris += [(a, o1, o2), (b, o1, o2)]
        flips.append(((a, b), (min(o1, o2), max(o1, o2))))
    return tris, flips


def circumcenter(A, B, C):
    ax, ay = A[0], A[1]
    bx, by = B[0], B[1]
    cx, cy = C[0], C[1]
    dd = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay)
          + (cx * cx + cy * cy) * (ay - by)) / dd
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx)
          + (cx * cx + cy * cy) * (bx - ax)) / dd
    return np.array([ux, uy])


def voronoi_segments(P, tris, hw, hh):
    segs = {}
    for (a, b), items in edge_map(tris).items():
        if len(items) == 2:
            t1, t2 = items[0][1], items[1][1]
            c1 = circumcenter(P[t1[0]], P[t1[1]], P[t1[2]])
            c2 = circumcenter(P[t2[0]], P[t2[1]], P[t2[2]])
            segs[(a, b)] = (c1, c2)
        else:
            o, t = items[0]
            cc = circumcenter(P[t[0]], P[t[1]], P[t[2]])
            e = P[b] - P[a]
            n = np.array([-e[1], e[0]])
            if np.dot(n, P[o] - P[a]) > 0:
                n = -n
            n = n / np.linalg.norm(n)
            tmax = 1e9
            for k, lim in ((0, hw), (1, hh)):
                if n[k] > 1e-9:
                    tmax = min(tmax, (lim - cc[k]) / n[k])
                elif n[k] < -1e-9:
                    tmax = min(tmax, (-lim - cc[k]) / n[k])
            if tmax > 0.05:
                segs[(a, b)] = (cc, cc + tmax * n)
    return segs


def make_map(region, hw, hh, shrink=1.0, edge=None):
    box = Rectangle(width=2 * hw, height=2 * hh)
    to_region(box, region)
    box.scale(shrink)
    if edge is not None:
        box.to_edge(edge, buff=SAFE + 0.3)
    s = box.width / (2 * hw)
    c = box.get_center()

    def M(p):
        return c + s * (p[0] * RIGHT + p[1] * UP)
    return M, s, box


def corner_arc(v, p1, p2, r, color=GREY_B):
    a1 = math.atan2(p1[1] - v[1], p1[0] - v[0])
    a2 = math.atan2(p2[1] - v[1], p2[0] - v[0])
    delta = (a2 - a1) % (2 * math.pi)
    if delta > math.pi:
        a1, delta = a2, 2 * math.pi - delta
    return Arc(radius=r, start_angle=a1, angle=delta, arc_center=v, color=color, stroke_width=3)


def zigzag(p, q, n=16, amp=0.1):
    p = np.array(p, dtype=float)
    q = np.array(q, dtype=float)
    v = q - p
    L = np.linalg.norm(v)
    u = v / L
    nrm = np.array([-u[1], u[0], 0.0])
    pts = [p, p + 0.1 * v]
    for k in range(n):
        t = 0.1 + 0.8 * (k + 0.5) / n
        pts.append(p + t * v + ((-1) ** k) * amp * nrm)
    pts += [p + 0.9 * v, q]
    return VMobject(color=GREY_B, stroke_width=3).set_points_as_corners(pts)


class S4Scene(EdScene):
    def construct(self):
        # ---------------- s4b1: sliver and its huge circle
        title1 = title_text("Why slivers are rare")
        sl_a, sl_b, sl_c = 3 * LEFT, 3 * RIGHT, 0.4 * UP
        sliver = Polygon(sl_a, sl_b, sl_c, color=RED, stroke_width=3,
                         fill_color=RED, fill_opacity=0.3)
        cc1 = -11.05 * UP
        r1 = float(np.linalg.norm(sl_a - cc1))
        half = math.asin(6.3 / r1)
        big_arc = Arc(radius=r1, start_angle=PI / 2 - half, angle=2 * half,
                      arc_center=cc1, color=RED, stroke_width=3)
        flat_lab = body_text("nearly in a line", font_size=28, color=GREY_B)
        flat_lab.next_to(sliver, UP, buff=0.5).shift(1.8 * RIGHT)

        with self.beat("s4b1") as d:
            self.play(Write(title1), run_time=0.15 * d)
            self.play(Create(sliver), run_time=0.2 * d)
            self.play(FadeIn(flat_lab, shift=0.2 * DOWN), run_time=0.1 * d)
            self.play(Create(big_arc), run_time=0.25 * d)

        # ---------------- s4b2: neighbor seeds
        inner = Dot(1.2 * DOWN, radius=0.1, color=YELLOW)
        outer = Dot(2 * LEFT + 1.2 * UP, radius=0.1, color=YELLOW)
        in_lab = body_text("inside", font_size=28, color=RED).next_to(inner, RIGHT, buff=0.25)
        out_lab = body_text("outside", font_size=28, color=GREY_B).next_to(outer, LEFT, buff=0.25)
        cap2 = body_text("big circle, likely not empty", font_size=30, color=GREY_B)
        to_region(cap2, "bottom")

        with self.beat("s4b2") as d:
            self.play(GrowFromCenter(inner), GrowFromCenter(outer), run_time=0.12 * d)
            self.play(Indicate(inner, color=RED, scale_factor=1.8), Flash(inner, color=RED),
                      FadeIn(in_lab), run_time=0.15 * d)
            self.play(FadeIn(out_lab), run_time=0.1 * d)
            self.play(Write(cap2), run_time=0.15 * d)
            self.play(Indicate(sliver, color=RED), run_time=0.15 * d)

        # ---------------- s4b4: the kite and the angle test
        title4 = title_text("The edge flip")
        kA, kB, kC, kD = 3 * LEFT, 1 * UP, 3 * RIGHT, 1 * DOWN
        k_pts = [kA, kB, kC, kD]
        k_dots = VGroup(*[Dot(p, radius=0.1, color=YELLOW).set_z_index(2) for p in k_pts])
        k_labels = VGroup(*[tex(n, color=YELLOW) for n in ("A", "B", "C", "D")])
        for lab, dot, dirn in zip(k_labels, k_dots, (LEFT, UP, RIGHT, DOWN)):
            lab.next_to(dot, dirn, buff=0.2)
        outline = Polygon(*k_pts, color=GREY_B, stroke_width=3)
        diag_ac = Line(kA, kC, color=GREY_B, stroke_width=4)
        diag_bd = Line(kB, kD, color=GREEN, stroke_width=4)
        fill_abc = Polygon(kA, kB, kC, stroke_width=0, fill_color=GREY_B, fill_opacity=0.2).set_z_index(-1)
        fill_adc = Polygon(kA, kD, kC, stroke_width=0, fill_color=GREY_B, fill_opacity=0.2).set_z_index(-1)
        fill_abd = Polygon(kA, kB, kD, stroke_width=0, fill_color=GREEN, fill_opacity=0.25).set_z_index(-1)
        fill_cbd = Polygon(kC, kB, kD, stroke_width=0, fill_color=GREEN, fill_opacity=0.25).set_z_index(-1)
        arc_b = corner_arc(kB, kA, kC, 0.4)
        arc_d = corner_arc(kD, kA, kC, 0.4)
        arc_a = corner_arc(kA, kB, kD, 0.6)
        arc_c = corner_arc(kC, kB, kD, 0.6)
        kite = VGroup(fill_abc, fill_adc, fill_abd, fill_cbd, outline, diag_ac, diag_bd,
                      arc_b, arc_d, arc_a, arc_c, k_dots, k_labels)
        to_region(kite, "left")
        cap4 = tex(r"\text{opposite angles sum} > 180^\circ \;\to\; \text{flip}", color=GREY_B)
        to_region(cap4, "bottom")

        with self.beat("s4b4") as d:
            self.clear_stage(run_time=0.05 * d)
            self.play(Write(title4), run_time=0.1 * d)
            self.play(LaggedStart(*[GrowFromCenter(m) for m in k_dots], lag_ratio=0.2),
                      FadeIn(k_labels), run_time=0.12 * d)
            self.play(Create(outline), Create(diag_ac), FadeIn(fill_abc, fill_adc), run_time=0.15 * d)
            self.play(Indicate(diag_ac, color=HIGHLIGHT), run_time=0.1 * d)
            self.play(Create(arc_b), Create(arc_d), run_time=0.1 * d)
            self.play(Write(cap4), run_time=0.12 * d)

        # ---------------- s4b5: apply the test, flip
        lab_b = tex(r"143.1^\circ", color=GREY_B).scale(0.7).next_to(k_labels[1], RIGHT, buff=0.25)
        lab_d = tex(r"143.1^\circ", color=GREY_B).scale(0.7).next_to(k_labels[3], RIGHT, buff=0.25)
        pa, pc = k_dots[0].get_center(), k_dots[2].get_center()
        lab_a = tex(r"36.9^\circ", color=GREY_B).scale(0.65).move_to(pa + 0.3 * (pc - pa))
        lab_c = tex(r"36.9^\circ", color=GREY_B).scale(0.65).move_to(pc + 0.3 * (pa - pc))
        ro1 = VGroup(body_text("angles at B, D", font_size=30, color=GREY_B),
                     tex(r"286^\circ > 180^\circ", color=RED)).arrange(DOWN, buff=0.3)
        to_region(ro1, "right")
        ro2 = VGroup(body_text("angles at A, C", font_size=30, color=GREY_B),
                     tex(r"73.7^\circ < 180^\circ", color=GREEN)).arrange(DOWN, buff=0.3)
        ro2.move_to(ro1)

        with self.beat("s4b5") as d:
            self.play(FadeIn(lab_b), FadeIn(lab_d), run_time=0.1 * d)
            self.play(FadeIn(ro1, shift=0.2 * LEFT), run_time=0.1 * d)
            self.wait(0.1 * d)
            self.play(diag_ac.animate.set_color(RED).set_stroke(width=7), run_time=0.06 * d)
            self.play(Uncreate(diag_ac), run_time=0.06 * d)
            self.play(Create(diag_bd), FadeOut(fill_abc, fill_adc), FadeIn(fill_abd, fill_cbd),
                      FadeOut(arc_b, arc_d, lab_b, lab_d), run_time=0.1 * d)
            self.play(Create(arc_a), Create(arc_c), FadeIn(lab_a), FadeIn(lab_c), run_time=0.1 * d)
            self.play(ReplacementTransform(ro1[0], ro2[0]), ReplacementTransform(ro1[1], ro2[1]),
                      run_time=0.1 * d)

        # ---------------- s4b6: Lawson flips on seven seeds
        final_tris, flips = lawson(SEEDS, INIT_TRIS)
        M6, s6, box6 = make_map("center", 2.8, 2.25)
        dots6 = VGroup(*[Dot(M6(p), radius=0.08, color=YELLOW).set_z_index(2) for p in SEEDS])
        edges6 = {e: Line(M6(SEEDS[e[0]]), M6(SEEDS[e[1]]), color=GREY_B, stroke_width=3)
                  for e in edge_list(INIT_TRIS)}
        title6 = title_text("maximizes the minimum angle")

        with self.beat("s4b6") as d:
            self.clear_stage(run_time=0.05 * d)
            self.play(FadeIn(dots6),
                      LaggedStart(*[Create(l) for l in edges6.values()], lag_ratio=0.1),
                      run_time=0.15 * d)
            per = 0.4 * d / max(1, len(flips))
            for (a, b), (o1, o2) in flips:
                old = edges6.pop((a, b))
                new = Line(M6(SEEDS[o1]), M6(SEEDS[o2]), color=GREEN, stroke_width=4)
                edges6[(o1, o2)] = new
                self.play(old.animate.set_color(RED).set_stroke(width=7), run_time=0.35 * per)
                self.play(Uncreate(old), Create(new), run_time=0.55 * per)
            self.play(*[e.animate.set_stroke(GREEN, width=4) for e in edges6.values()],
                      Write(title6), run_time=0.15 * d)

        # ---------------- s4b7: unavoidable thin triangle
        mesh6 = VGroup(*edges6.values(), dots6)
        ins_pts = [1.3 * np.array(p) for p in ([-2.0, -1.0], [0.0, -0.85], [2.0, -1.0], [0.0, 1.0])]
        M7, s7, box7 = make_map("right", 3.0, 1.6)
        ins_dots = VGroup(*[Dot(M7(p), radius=0.08, color=YELLOW).set_z_index(2) for p in ins_pts])
        ins_edges = VGroup(*[Line(M7(ins_pts[i]), M7(ins_pts[j]), color=GREEN, stroke_width=3)
                             for i, j in ((0, 2), (0, 3), (2, 3), (1, 0), (1, 2), (1, 3))])
        thin = Polygon(M7(ins_pts[0]), M7(ins_pts[1]), M7(ins_pts[2]), color=RED, stroke_width=5,
                       fill_color=RED, fill_opacity=0.3).set_z_index(1)
        unav = body_text("unavoidable here", font_size=28, color=GREY_B).next_to(thin, DOWN, buff=0.4)

        with self.beat("s4b7") as d:
            mesh6.generate_target()
            to_region(mesh6.target, "left")
            mesh6.target.set_opacity(0.3)
            self.play(MoveToTarget(mesh6), run_time=0.15 * d)
            self.play(LaggedStart(*[GrowFromCenter(m) for m in ins_dots], lag_ratio=0.2), run_time=0.1 * d)
            self.play(LaggedStart(*[Create(l) for l in ins_edges], lag_ratio=0.15), run_time=0.15 * d)
            self.play(Create(thin), run_time=0.12 * d)
            self.play(FadeIn(unav), run_time=0.1 * d)

        # ---------------- s4b8: springs on a sliver
        title8 = title_text("Every edge becomes a spring")
        k = 1.8
        sp_l, sp_r = 3 * k * LEFT, 3 * k * RIGHT
        apex_y = ValueTracker(0.4 * k)

        def apex():
            return apex_y.get_value() * UP

        tri8 = always_redraw(lambda: Polygon(sp_l, sp_r, apex(), stroke_width=0,
                                             fill_color=RED, fill_opacity=0.35))
        base_spring = zigzag(sp_l, sp_r, n=30)
        left_spring = always_redraw(lambda: zigzag(sp_l, apex()))
        right_spring = always_redraw(lambda: zigzag(apex(), sp_r))
        corner_dots = VGroup(Dot(sp_l, radius=0.1, color=YELLOW),
                             Dot(sp_r, radius=0.1, color=YELLOW)).set_z_index(2)
        apex_dot = always_redraw(lambda: Dot(apex(), radius=0.1, color=YELLOW).set_z_index(2))
        L0 = float(np.linalg.norm(sp_l - 0.4 * k * UP))
        dl = DecimalNumber(0, num_decimal_places=1, include_sign=True, font_size=36, color=GREY_B)
        dl.add_updater(lambda m: m.set_value(100 * (np.linalg.norm(sp_l - apex()) - L0) / L0))
        dl_row = VGroup(tex(r"\Delta L =", color=GREY_B), dl, tex(r"\%", color=GREY_B)).arrange(RIGHT, buff=0.15)
        dl_row.next_to(base_spring, DOWN, buff=1.1)
        resist = body_text("barely resists", font_size=30, color=GREY_B)
        to_region(resist, "bottom")

        with self.beat("s4b8") as d:
            self.clear_stage(run_time=0.06 * d)
            self.play(Write(title8), run_time=0.1 * d)
            self.play(FadeIn(tri8), Create(base_spring), Create(left_spring), Create(right_spring),
                      FadeIn(corner_dots), FadeIn(apex_dot), FadeIn(dl_row), run_time=0.15 * d)
            self.wait(0.1 * d)
            self.play(apex_y.animate.set_value(-0.4 * k), run_time=0.3 * d, rate_func=linear)
            self.play(FadeIn(resist, shift=0.2 * UP), run_time=0.1 * d)
            for m in (tri8, left_spring, right_spring, apex_dot, dl):
                m.clear_updaters()

        # ---------------- s4b9: slivers vs Delaunay
        title9 = title_text("Thin triangles hurt simulations")
        ML, sL, boxL = make_map("left", 2.8, 2.25, shrink=0.75)
        MR, sR, boxR = make_map("right", 2.8, 2.25, shrink=0.75)
        left_edges = VGroup(*[Line(ML(SEEDS[e[0]]), ML(SEEDS[e[1]]), color=RED, stroke_width=3)
                              for e in edge_list(INIT_TRIS)])
        flat = Polygon(ML(SEEDS[0]), ML(SEEDS[1]), ML(SEEDS[4]), stroke_width=0,
                       fill_color=RED, fill_opacity=0.4).set_z_index(-1)
        left_dots = VGroup(*[Dot(ML(p), radius=0.07, color=YELLOW).set_z_index(2) for p in SEEDS])
        right_edges = VGroup(*[Line(MR(SEEDS[e[0]]), MR(SEEDS[e[1]]), color=GREEN, stroke_width=3)
                               for e in edge_list(final_tris)])
        right_dots = VGroup(*[Dot(MR(p), radius=0.07, color=YELLOW).set_z_index(2) for p in SEEDS])
        lab_sl = body_text("slivers", font_size=30, color=GREY_B).next_to(boxL, DOWN, buff=0.2)
        lab_de = body_text("Delaunay", font_size=30, color=GREY_B).next_to(boxR, DOWN, buff=0.2)

        with self.beat("s4b9") as d:
            self.clear_stage(run_time=0.06 * d)
            self.play(Write(title9), run_time=0.1 * d)
            self.play(FadeIn(left_dots), Create(left_edges), FadeIn(flat), run_time=0.18 * d)
            self.play(FadeIn(right_dots), Create(right_edges), run_time=0.18 * d)
            self.play(FadeIn(lab_sl), FadeIn(lab_de), run_time=0.1 * d)

        # ---------------- s4b10: the full answer
        hw10, hh10 = 3.8, 2.6
        M10, s10, box10 = make_map("center", hw10, hh10, edge=LEFT)
        vor = voronoi_segments(SEEDS, final_tris, hw10, hh10)
        vor_lines = {e: Line(M10(p), M10(q), color=BLUE, stroke_width=3) for e, (p, q) in vor.items()}
        del_lines = {e: Line(M10(SEEDS[e[0]]), M10(SEEDS[e[1]]), color=GREEN, stroke_width=3)
                     for e in edge_list(final_tris)}
        dots10 = VGroup(*[Dot(M10(p), radius=0.08, color=YELLOW).set_z_index(2) for p in SEEDS])
        tri_sorted = sorted(tuple(sorted(t)) for t in final_tris)
        pick_idx = [0, 2, 4] if len(tri_sorted) >= 5 else list(range(min(3, len(tri_sorted))))
        circ_groups = []
        for i in pick_idx:
            t = tri_sorted[i]
            ccp = circumcenter(SEEDS[t[0]], SEEDS[t[1]], SEEDS[t[2]])
            R = float(np.linalg.norm(ccp - SEEDS[t[0]]))
            circ = Circle(radius=s10 * R, color=ORANGE, stroke_width=3).move_to(M10(ccp))
            cdot = Dot(M10(ccp), radius=0.06, color=ORANGE)
            circ_groups.append(VGroup(circ, cdot))
        caps = VGroup(body_text("shared cell edge", font_size=28, color=GREY_B),
                      body_text("empty circle", font_size=28, color=GREY_B),
                      body_text("max smallest angle", font_size=28, color=GREY_B))
        caps.arrange(DOWN, aligned_edge=LEFT, buff=0.5)
        caps.next_to(box10, RIGHT, buff=0.7)
        fit_width(caps, 5.0)

        with self.beat("s4b10") as d:
            self.clear_stage(run_time=0.05 * d)
            self.play(LaggedStart(*[GrowFromCenter(m) for m in dots10], lag_ratio=0.1), run_time=0.08 * d)
            self.play(Create(VGroup(*vor_lines.values())), Create(VGroup(*del_lines.values())),
                      run_time=0.17 * d)
            self.play(FadeIn(caps[0], shift=0.2 * LEFT), run_time=0.07 * d)
            self.play(FadeIn(circ_groups[0]), FadeIn(caps[1], shift=0.2 * LEFT), run_time=0.08 * d)
            for j in range(1, len(circ_groups)):
                self.play(FadeOut(circ_groups[j - 1]), FadeIn(circ_groups[j]), run_time=0.1 * d)
            self.play(FadeIn(caps[2], shift=0.2 * LEFT), run_time=0.08 * d)

        # ---------------- s4b11: springs match tear lines
        em_final = edge_map(final_tris)
        interior = [e for e in edge_list(final_tris) if len(em_final[e]) == 2 and e in vor]
        pairs = [interior[0], interior[3]] if len(interior) >= 4 else interior[:2]
        title11 = title_text("Next: Mass-Spring Cloth")

        with self.beat("s4b11") as d:
            self.play(FadeOut(circ_groups[-1]), FadeOut(caps), run_time=0.1 * d)
            for e in pairs:
                g, b = del_lines[e], vor_lines[e]
                self.play(g.animate.set_stroke(width=10), b.animate.set_stroke(width=10), run_time=0.1 * d)
                self.play(g.animate.set_stroke(width=3), b.animate.set_stroke(width=3), run_time=0.08 * d)
            self.play(Write(title11), run_time=0.15 * d)
