// Galaxy layout: link-aware balloon (nested radial) tree seed, optional force relaxation,
// and stable incremental insertion. Pure TS (no DOM) so it runs in the browser, a worker, or node.
//
// World units: 1 unit = 1 CSS px at zoom 1.
import { forceCollide, forceLink, forceSimulation, forceX, forceY, type SimulationNodeDatum } from 'd3-force'
import { quadtree, type Quadtree } from 'd3-quadtree'
import type { GLink, GNode, Library } from './data.ts'

export type XY = { x: number; y: number }
export type Positions = Map<string, XY>

/** Collision radius of a node by depth (root, subject, area, topic, concept, deeper). */
export const RAD = [34, 22, 11, 7, 4.5, 3.5]
/** Radius a leaf reserves around itself (its own disk) by depth. */
const LEAF_RHO = [60, 40, 26, 17, 10, 8]
/** Minimum radius of the ring a node's children sit on, by the parent's depth. */
const RMIN = [520, 150, 62, 34, 22, 18]
/** Angular spread of a node's children, by the parent's depth: subjects and root use the full circle, deeper levels fan outward. */
const SPAN = [2 * Math.PI, 2 * Math.PI, 1.3 * Math.PI, 1.15 * Math.PI, Math.PI, Math.PI]
/** Extra clearance required between nodes of different subjects, so galaxies stay visually separate. */
export const GALAXY_GAP = 46

const rad = (depth: number) => RAD[Math.min(depth, RAD.length - 1)]
const at = <T,>(xs: T[], d: number) => xs[Math.min(d, xs.length - 1)]

type T = {
  n: GNode
  kids: T[]
  rho: number // radius of the disk that holds the whole subtree, centred on the node
  ringR: number
  ext: Map<string, number> // child id -> angular extent on the ring
}

function buildTrees(nodes: GNode[]): Map<string, T> {
  const byId = new Map<string, T>()
  for (const n of nodes) byId.set(n.id, { n, kids: [], rho: 0, ringR: 0, ext: new Map() })
  for (const t of byId.values()) if (t.n.parent !== null) byId.get(t.n.parent)?.kids.push(t)
  return byId
}

/** Bottom-up: each subtree's disk radius and its children's ring radius (Lin & Yen style balloon drawing). */
function measure(t: T): number {
  const d = t.n.depth
  if (!t.kids.length) return (t.rho = at(LEAF_RHO, d))
  for (const k of t.kids) measure(k)
  const span = at(SPAN, d)
  const maxK = Math.max(...t.kids.map(k => k.rho))
  const need = (R: number) => t.kids.reduce((s, k) => s + 2 * Math.asin(Math.min(1, k.rho / R)), 0)
  let lo = Math.max(at(RMIN, d), rad(d) + maxK)
  if (need(lo) > span) {
    let hi = lo * 2
    while (need(hi) > span) hi *= 2
    for (let i = 0; i < 40; i++) {
      const mid = (lo + hi) / 2
      if (need(mid) > span) lo = mid
      else hi = mid
    }
    lo = hi
  }
  t.ringR = lo
  for (const k of t.kids) t.ext.set(k.n.id, 2 * Math.asin(Math.min(1, k.rho / lo)))
  return (t.rho = lo + maxK)
}

type Pref = { phi: number; w: number }
/** Children counts up to this are ordered by exhaustive search; above it, barycentre + pairwise swaps (see bench/prof.ts). */
let exhaustiveMax = 5
export const setExhaustiveMax = (k: number) => {
  exhaustiveMax = k
}

/** Angles for children in a given order. Full circle: slack spread evenly from `rot`. Fan: packed and centred on `dir`. */
function slotAngles(order: T[], ext: Map<string, number>, full: boolean, dir: number, rot: number): number[] {
  const e = order.map(k => ext.get(k.n.id)!)
  const used = e.reduce((a, b) => a + b, 0)
  const out: number[] = []
  if (full) {
    const gap = (2 * Math.PI - used) / order.length
    let a = rot
    for (let i = 0; i < order.length; i++) {
      out.push(a + e[i] / 2)
      a += e[i] + gap
    }
  } else {
    const gap = order.length > 1 ? Math.min(0.12, (at(SPAN, order[0].n.depth - 1) - used) / (order.length - 1)) : 0
    let a = dir - (used + gap * (order.length - 1)) / 2
    for (let i = 0; i < order.length; i++) {
      out.push(a + e[i] / 2)
      a += e[i] + gap
    }
  }
  return out
}

/**
 * Choose the circular (or fan) order of a node's children, and for a full circle its rotation, minimising
 *   sum_i sum_{links leaving subtree(i)} w (1 - cos(theta_i - phi))   (point toward what you link to)
 * + sum_{i<j} W_ij (1 - cos(theta_i - theta_j))                        (linked siblings sit together)
 * Exhaustive for <= exhaustiveMax children, otherwise barycentre start + pairwise-swap hill climbing.
 */
function orderKids(t: T, full: boolean, dir: number, prefs: Map<string, Pref[]>, W: Map<string, number>): { order: T[]; rot: number } {
  const kids = t.kids
  const k = kids.length
  const key = (a: string, b: string) => (a < b ? `${a}|${b}` : `${b}|${a}`)
  const hasSib = [...W.values()].some(v => v > 0)
  const hasPref = kids.some(c => (prefs.get(c.n.id) ?? []).length)
  if (k <= 1 || (!hasSib && !hasPref)) return { order: kids, rot: full ? -Math.PI / 2 - (t.ext.get(kids[0]?.n.id) ?? 0) / 2 : 0 }

  const cost = (order: T[]): { c: number; rot: number } => {
    let rot = 0
    if (full) {
      // optimal rotation for the preference term, closed form
      const base = slotAngles(order, t.ext, true, 0, 0)
      let sx = 0
      let sy = 0
      order.forEach((c, i) => {
        for (const p of prefs.get(c.n.id) ?? []) {
          sx += p.w * Math.cos(p.phi - base[i])
          sy += p.w * Math.sin(p.phi - base[i])
        }
      })
      rot = sx === 0 && sy === 0 ? -Math.PI / 2 : Math.atan2(sy, sx)
    }
    const th = slotAngles(order, t.ext, full, dir, rot)
    let c = 0
    order.forEach((ch, i) => {
      for (const p of prefs.get(ch.n.id) ?? []) c += p.w * (1 - Math.cos(th[i] - p.phi))
    })
    if (hasSib)
      for (let i = 0; i < k; i++)
        for (let j = i + 1; j < k; j++) {
          const w = W.get(key(order[i].n.id, order[j].n.id))
          if (w) c += w * (1 - Math.cos(th[i] - th[j]))
        }
    return { c, rot }
  }

  if (k <= exhaustiveMax) {
    let best = { c: Infinity, rot: 0 }
    let bestOrder = kids
    const rest = kids.slice(1)
    const perm = (arr: T[], l: number) => {
      if (l === arr.length) {
        const order = full ? [kids[0], ...arr] : arr
        const r = cost(order)
        if (r.c < best.c - 1e-9) {
          best = r
          bestOrder = order.slice()
        }
        return
      }
      for (let i = l; i < arr.length; i++) {
        ;[arr[l], arr[i]] = [arr[i], arr[l]]
        perm(arr, l + 1)
        ;[arr[l], arr[i]] = [arr[i], arr[l]]
      }
    }
    // full circle: fixing the first child removes rotational duplicates
    perm(full ? rest : kids.slice(), 0)
    return { order: bestOrder, rot: best.rot }
  }
  // larger: start from the barycentre (circular mean of preferences), then swap-improve
  const meanPhi = (c: T) => {
    let sx = 0
    let sy = 0
    for (const p of prefs.get(c.n.id) ?? []) {
      sx += p.w * Math.cos(p.phi - dir)
      sy += p.w * Math.sin(p.phi - dir)
    }
    return sx === 0 && sy === 0 ? 0 : Math.atan2(sy, sx)
  }
  let order = kids.slice().sort((a, b) => meanPhi(a) - meanPhi(b))
  let cur = cost(order)
  for (let pass = 0; pass < 20; pass++) {
    let improved = false
    for (let i = 0; i < k; i++)
      for (let j = i + 1; j < k; j++) {
        const o = order.slice()
        ;[o[i], o[j]] = [o[j], o[i]]
        const r = cost(o)
        if (r.c < cur.c - 1e-9) {
          order = o
          cur = r
          improved = true
        }
      }
    if (!improved) break
  }
  return { order, rot: cur.rot }
}

type LinkIndex = { anc: Map<string, string[]>; byNode: Map<string, GLink[]> }

function indexLinks(nodes: GNode[], links: GLink[]): LinkIndex {
  const parent = new Map(nodes.map(n => [n.id, n.parent]))
  const anc = new Map<string, string[]>()
  const chain = (id: string): string[] => {
    const hit = anc.get(id)
    if (hit) return hit
    const out: string[] = []
    let c: string | null | undefined = id
    const seen = new Set<string>()
    while (c != null && !seen.has(c)) {
      seen.add(c)
      out.push(c)
      c = parent.get(c)
    }
    anc.set(id, out)
    return out
  }
  const byNode = new Map<string, GLink[]>()
  for (const l of links) {
    for (const end of [l.a, l.b]) for (const a of chain(end)) byNode.set(a, [...(byNode.get(a) ?? []), l])
  }
  for (const n of nodes) chain(n.id)
  return { anc, byNode }
}

/** Position of the deepest ancestor-or-self of `id` that is already placed. */
function bestKnown(id: string, idx: LinkIndex, pos: Positions): XY | null {
  for (const a of idx.anc.get(id) ?? []) {
    const p = pos.get(a)
    if (p) return p
  }
  return null
}

/** Children order + placement for node t (already placed at pos(t)). Returns child positions. */
function placeKids(t: T, dir: number, pos: Positions, idx: LinkIndex, useLinks: boolean) {
  if (!t.kids.length) return
  const d = t.n.depth
  const full = at(SPAN, d) >= 2 * Math.PI - 1e-6
  const p = pos.get(t.n.id)!
  const prefs = new Map<string, Pref[]>()
  const W = new Map<string, number>()
  if (useLinks) {
    const childOf = (id: string): string | undefined => {
      const ch = idx.anc.get(id)
      if (!ch) return undefined
      const i = ch.indexOf(t.n.id)
      return i > 0 ? ch[i - 1] : undefined
    }
    for (const l of idx.byNode.get(t.n.id) ?? []) {
      const ca = childOf(l.a)
      const cb = childOf(l.b)
      if (ca && cb) {
        if (ca !== cb) {
          const k = ca < cb ? `${ca}|${cb}` : `${cb}|${ca}`
          W.set(k, (W.get(k) ?? 0) + 1)
        }
        continue
      }
      const [inside, other] = ca ? [ca, l.b] : [cb!, l.a]
      const q = bestKnown(other, idx, pos)
      if (!q || (q.x === p.x && q.y === p.y)) continue
      prefs.set(inside, [...(prefs.get(inside) ?? []), { phi: Math.atan2(q.y - p.y, q.x - p.x), w: 1 }])
    }
  }
  const { order, rot } = orderKids(t, full, dir, prefs, W)
  const th = slotAngles(order, t.ext, full, dir, rot)
  order.forEach((k, i) => pos.set(k.n.id, { x: p.x + t.ringR * Math.cos(th[i]), y: p.y + t.ringR * Math.sin(th[i]) }))
  t.kids = order
}

/** Top-down, breadth-first so that when a level is ordered, every shallower node is already placed (link targets are known). */
function placeBFS(root: T, rootPos: XY, rootDir: number, pos: Positions, idx: LinkIndex, useLinks: boolean) {
  pos.set(root.n.id, rootPos)
  const dirOf = new Map<string, number>([[root.n.id, rootDir]])
  let level: T[] = [root]
  while (level.length) {
    const next: T[] = []
    for (const t of level) {
      placeKids(t, dirOf.get(t.n.id)!, pos, idx, useLinks)
      const p = pos.get(t.n.id)!
      for (const k of t.kids) {
        const q = pos.get(k.n.id)!
        dirOf.set(k.n.id, Math.atan2(q.y - p.y, q.x - p.x))
        next.push(k)
      }
    }
    level = next
  }
}

export type LayoutOpts = { useLinks?: boolean; relax?: boolean; relaxTicks?: number }
export type LayoutStats = { seedMs: number; relaxMs: number; totalMs: number }

/** Full layout from scratch (first load, or when nothing is stored yet). */
export function layoutAll(lib: Library, opts: LayoutOpts = {}): { pos: Positions; stats: LayoutStats } {
  const t0 = performance.now()
  const trees = buildTrees(lib.nodes)
  const root = [...trees.values()].find(t => t.n.parent === null)!
  measure(root)
  const idx = indexLinks(lib.nodes, lib.links)
  const pos: Positions = new Map()
  placeBFS(root, { x: 0, y: 0 }, -Math.PI / 2, pos, idx, opts.useLinks ?? true)
  const t1 = performance.now()
  if (opts.relax) relax(lib, pos, new Set(lib.nodes.filter(n => n.depth >= 2).map(n => n.id)), opts.relaxTicks ?? 200, 0.15)
  const t2 = performance.now()
  return { pos, stats: { seedMs: t1 - t0, relaxMs: t2 - t1, totalMs: t2 - t0 } }
}

type SimNode = SimulationNodeDatum & { id: string; depth: number; ax: number; ay: number; anchor: number }

/**
 * Force relaxation: tree springs at their seeded length, weak cross-link springs, collision, and anchors that hold
 * each node near where it started. Only `free` nodes move; everything else in `pos` is fixed (fx/fy).
 */
export function relax(lib: Library, pos: Positions, free: Set<string>, ticks: number, anchor: number, anchorOf?: (id: string) => number) {
  const byId = new Map(lib.nodes.map(n => [n.id, n]))
  const nodes: SimNode[] = []
  const m = new Map<string, SimNode>()
  for (const [id, p] of pos) {
    const n = byId.get(id)
    if (!n) continue
    const s: SimNode = { id, depth: n.depth, x: p.x, y: p.y, ax: p.x, ay: p.y, anchor: anchorOf ? anchorOf(id) : anchor }
    if (!free.has(id)) {
      s.fx = p.x
      s.fy = p.y
    }
    nodes.push(s)
    m.set(id, s)
  }
  const tree = lib.nodes
    .filter(n => n.parent && m.has(n.id) && m.has(n.parent) && (free.has(n.id) || free.has(n.parent)))
    .map(n => {
      const a = pos.get(n.parent!)!
      const b = pos.get(n.id)!
      return { source: n.parent!, target: n.id, d: Math.hypot(a.x - b.x, a.y - b.y) }
    })
  const cross = lib.links.filter(l => m.has(l.a) && m.has(l.b) && (free.has(l.a) || free.has(l.b))).map(l => ({ source: l.a, target: l.b }))
  const sim = forceSimulation(nodes)
    .stop()
    .force('tree', forceLink<SimNode, { source: string; target: string; d: number }>(tree).id(d => d.id).distance(l => l.d).strength(0.6))
    .force('cross', forceLink<SimNode, { source: string; target: string }>(cross).id(d => d.id).distance(40).strength(0.012))
    .force('collide', forceCollide<SimNode>(d => rad(d.depth) + 4).strength(0.8).iterations(2))
    .force('ax', forceX<SimNode>(d => d.ax).strength(d => d.anchor))
    .force('ay', forceY<SimNode>(d => d.ay).strength(d => d.anchor))
  sim.alpha(0.6).alphaDecay(1 - Math.pow(0.001, 1 / ticks))
  for (let i = 0; i < ticks; i++) sim.tick()
  for (const s of nodes) if (free.has(s.id)) pos.set(s.id, { x: s.x!, y: s.y! })
}

// ---------------------------------------------------------------- incremental insertion

export type InsertStats = {
  ms: number
  subtrees: number
  candidates: number
  fallbackRelax: boolean
  minClearance: number
}

type Ex = { x: number; y: number; r: number; subject: number; id: string }

/**
 * Place new nodes without disturbing existing ones.
 * For each new subtree (a new node whose parent is already placed):
 *   1. lay the subtree out locally with the same balloon rules (children ordered toward their links);
 *   2. search candidate anchor points around the parent (on and beyond the parent's child ring, within its fan;
 *      for a new subject, a polar grid around the library core) for a rigid placement whose every node clears
 *      every existing node by the collision radii (+ GALAXY_GAP across subjects);
 *   3. take the feasible candidate with the lowest cost: distance from the parent's ring + link length to what it links to;
 *   4. only if no candidate is feasible, run a local relaxation where nearby existing nodes may move, strongly anchored.
 * Existing positions are never recomputed, so the only displacement comes from step 4.
 */
export function insert(lib: Library, pos: Positions, opts: { relaxAlways?: boolean } = {}): { pos: Positions; stats: InsertStats } {
  const t0 = performance.now()
  const out: Positions = new Map(pos)
  const trees = buildTrees(lib.nodes)
  const idx = indexLinks(lib.nodes, lib.links)
  const newIds = new Set(lib.nodes.filter(n => !pos.has(n.id)).map(n => n.id))
  const roots = lib.nodes.filter(n => newIds.has(n.id) && n.parent !== null && !newIds.has(n.parent)).sort((a, b) => a.depth - b.depth)
  let candidates = 0
  let fallback = false
  let minClear = Infinity

  const existing = (): Quadtree<Ex> => {
    const byId = new Map(lib.nodes.map(n => [n.id, n]))
    return quadtree<Ex>()
      .x(d => d.x)
      .y(d => d.y)
      .addAll([...out].filter(([id]) => byId.has(id)).map(([id, p]) => ({ id, x: p.x, y: p.y, r: rad(byId.get(id)!.depth), subject: byId.get(id)!.subject })))
  }

  for (const rn of roots) {
    const t = trees.get(rn.id)!
    measure(t)
    const parent = trees.get(rn.parent!)!
    const pp = out.get(parent.n.id)!
    const gp = parent.n.parent ? out.get(parent.n.parent) : undefined
    const outward = gp ? Math.atan2(pp.y - gp.y, pp.x - gp.x) : -Math.PI / 2
    // parent's current ring radius = median distance to its placed children
    const placedKids = parent.kids.filter(k => out.has(k.n.id)).map(k => Math.hypot(out.get(k.n.id)!.x - pp.x, out.get(k.n.id)!.y - pp.y))
    placedKids.sort((a, b) => a - b)
    const ring = placedKids.length ? placedKids[Math.floor(placedKids.length / 2)] : Math.max(at(RMIN, parent.n.depth), rad(parent.n.depth) + t.rho)

    // local layout of the new subtree at the origin, facing +x
    const local: Positions = new Map()
    placeBFS(t, { x: 0, y: 0 }, 0, local, idx, false)
    const members = [...local.keys()]
    const memberNode = members.map(id => trees.get(id)!.n)

    // link targets outside the subtree that are already placed
    const targets: XY[] = []
    for (const id of members)
      for (const l of idx.byNode.get(id) ?? []) {
        const other = local.has(l.a) ? l.b : l.a
        if (local.has(other)) continue
        const q = bestKnown(other, idx, out)
        if (q) targets.push(q)
      }

    const qt = existing()
    const clearance = (cx: number, cy: number, th: number, limit: number): number => {
      const c = Math.cos(th)
      const s = Math.sin(th)
      let worst = Infinity
      for (let i = 0; i < members.length; i++) {
        const lp = local.get(members[i])!
        const x = cx + lp.x * c - lp.y * s
        const y = cy + lp.x * s + lp.y * c
        const n = memberNode[i]
        const r = rad(n.depth)
        const R = r + RAD[1] + GALAXY_GAP
        qt.visit((q, x0, y0, x1, y1) => {
          if (!('length' in q)) {
            let leaf: typeof q | undefined = q
            while (leaf) {
              const e = leaf.data
              const gap = Math.hypot(e.x - x, e.y - y) - r - e.r - (e.subject !== n.subject ? GALAXY_GAP : 6)
              if (gap < worst) worst = gap
              leaf = leaf.next
            }
          }
          return x0 > x + R || x1 < x - R || y0 > y + R || y1 < y - R
        })
        if (worst < limit) return worst
      }
      return worst
    }

    const linkCost = (cx: number, cy: number, norm: number) => (targets.length ? targets.reduce((s, q) => s + Math.hypot(q.x - cx, q.y - cy), 0) / targets.length / norm : 0)
    let best: { cx: number; cy: number; th: number; score: number; clear: number } | null = null
    let bestInfeasible: { cx: number; cy: number; th: number; score: number; clear: number } | null = null
    const isSubject = parent.n.parent === null
    const span = at(SPAN, parent.n.depth)
    const angStep = isSubject ? (2 * Math.PI) / 180 : Math.PI / 60
    const radii = isSubject ? Array.from({ length: 16 }, (_, i) => ring + i * 0.35 * t.rho) : [1, 1.12, 1.25, 1.4, 1.6, 1.85, 2.2, 2.6, 3.2].map(f => ring * f)
    const a0 = isSubject ? -Math.PI : outward - span / 2 - 0.25
    const a1 = isSubject ? Math.PI : outward + span / 2 + 0.25
    for (const r of radii) {
      for (let a = a0; a <= a1 + 1e-9; a += angStep) {
        candidates++
        const cx = pp.x + r * Math.cos(a)
        const cy = pp.y + r * Math.sin(a)
        const score = r / ring + (isSubject ? 0 : 0.35 * Math.abs(Math.atan2(Math.sin(a - outward), Math.cos(a - outward)))) + 1.2 * linkCost(cx, cy, ring * 3)
        if (best && score >= best.score) continue
        const clear = clearance(cx, cy, a, 0)
        if (clear >= 0) best = { cx, cy, th: a, score, clear }
        else if (!best) {
          // exact clearance only matters while nothing feasible has been found (fallback choice)
          const exact = clearance(cx, cy, a, -Infinity)
          if (!bestInfeasible || exact > bestInfeasible.clear) bestInfeasible = { cx, cy, th: a, score, clear: exact }
        }
      }
    }
    const pick = best ?? bestInfeasible!
    minClear = Math.min(minClear, pick.clear)
    const c = Math.cos(pick.th)
    const s = Math.sin(pick.th)
    for (const id of members) {
      const lp = local.get(id)!
      out.set(id, { x: pick.cx + lp.x * c - lp.y * s, y: pick.cy + lp.x * s + lp.y * c })
    }
    if (!best || opts.relaxAlways) {
      fallback = true
      // local relaxation: new nodes free (weak anchor), existing nodes within reach free but strongly anchored
      const reach = t.rho * 2 + 80
      const free = new Set<string>(members)
      const anchors = new Map<string, number>()
      for (const id of members) anchors.set(id, 0.05)
      for (const [id, p] of out) {
        if (free.has(id)) continue
        if (Math.hypot(p.x - pick.cx, p.y - pick.cy) < reach && id !== 'root') {
          free.add(id)
          anchors.set(id, 0.5)
        }
      }
      relax(lib, out, free, 120, 0.3, id => anchors.get(id) ?? 0.3)
    }
  }
  return { pos: out, stats: { ms: performance.now() - t0, subtrees: roots.length, candidates, fallbackRelax: fallback, minClearance: minClear } }
}

// ---------------------------------------------------------------- metrics

export function displacement(before: Positions, after: Positions): { mean: number; p95: number; max: number; movedOver1: number; n: number } {
  const ds: number[] = []
  for (const [id, a] of before) {
    const b = after.get(id)
    if (b) ds.push(Math.hypot(a.x - b.x, a.y - b.y))
  }
  ds.sort((a, b) => a - b)
  const mean = ds.reduce((s, d) => s + d, 0) / Math.max(1, ds.length)
  return { mean, p95: ds[Math.floor(ds.length * 0.95)] ?? 0, max: ds[ds.length - 1] ?? 0, movedOver1: ds.filter(d => d > 1).length, n: ds.length }
}

/** Pairs of nodes closer than their collision radii (same subject) or radii + GALAXY_GAP/2 (different subjects). */
export function overlaps(lib: Library, pos: Positions): { same: number; cross: number } {
  const pts = lib.nodes.filter(n => pos.has(n.id)).map(n => ({ ...pos.get(n.id)!, n }))
  const qt = quadtree<(typeof pts)[number]>().x(d => d.x).y(d => d.y).addAll(pts)
  let same = 0
  let cross = 0
  for (const p of pts) {
    const R = rad(p.n.depth) + RAD[1] + GALAXY_GAP
    qt.visit((q, x0, y0, x1, y1) => {
      if (!('length' in q)) {
        let leaf: typeof q | undefined = q
        while (leaf) {
          const e = leaf.data
          if (e.n.id > p.n.id) {
            const d = Math.hypot(e.x - p.x, e.y - p.y)
            if (e.n.subject === p.n.subject) {
              if (d < rad(e.n.depth) + rad(p.n.depth)) same++
            } else if (d < rad(e.n.depth) + rad(p.n.depth) + GALAXY_GAP / 2 && p.n.depth > 0 && e.n.depth > 0) cross++
          }
          leaf = leaf.next
        }
      }
      return x0 > p.x + R || x1 < p.x - R || y0 > p.y + R || y1 < p.y - R
    })
  }
  return { same, cross }
}

export function crossLinkLength(lib: Library, pos: Positions): number {
  let s = 0
  for (const l of lib.links) {
    const a = pos.get(l.a)
    const b = pos.get(l.b)
    if (a && b) s += Math.hypot(a.x - b.x, a.y - b.y)
  }
  return s
}

export function bbox(pos: Positions) {
  let x0 = Infinity
  let y0 = Infinity
  let x1 = -Infinity
  let y1 = -Infinity
  for (const p of pos.values()) {
    x0 = Math.min(x0, p.x)
    y0 = Math.min(y0, p.y)
    x1 = Math.max(x1, p.x)
    y1 = Math.max(y1, p.y)
  }
  return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 }
}
