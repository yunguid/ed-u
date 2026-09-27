// Galaxy layout: a link-aware balloon (nested radial) tree, stable incremental insertion, and subject hues.
// Pure TS with no DOM, so node runs it in tests and benchmarks. World units: 1 unit = 1 CSS px at zoom 1.
import { quadtree, type Quadtree } from 'd3-quadtree'

export type XY = { x: number; y: number }
export type Positions = Map<number, XY>
/**
 * A node as the layout sees it. depth is the galaxy depth (store depth + 1; 0 is the virtual Library core, id CORE).
 * subject is the id of the node's top-level ancestor (itself for a subject), -1 for the core: nodes of different
 * subjects keep GALAXY_GAP apart.
 */
export type LNode = { id: number; parent: number | null; depth: number; subject: number }
/** A soft link (builds_on or related); the layout uses only its endpoints. */
export type LLink = { a: number; b: number }
export type Library = { nodes: LNode[]; links: LLink[] }

/** Id of the virtual Library core (store ids start at 1). It sits at the origin and is never stored. */
export const CORE = 0

/** Collision radius by galaxy depth (core, subject, area, topic, concept, deeper). */
export const RAD = [34, 22, 11, 7, 4.5, 3.5]
/** Radius a leaf reserves around itself (its own disk) by depth. */
const LEAF_RHO = [60, 40, 26, 17, 10, 8]
/** Minimum radius of the ring a node's children sit on, by the parent's depth. */
const RMIN = [520, 150, 62, 34, 22, 18]
/** Angular spread of a node's children by the parent's depth: the core and subjects use the full circle, deeper levels fan outward. */
const SPAN = [2 * Math.PI, 2 * Math.PI, 1.3 * Math.PI, 1.15 * Math.PI, Math.PI, Math.PI]
/** Extra clearance between nodes of different subjects, so galaxies stay visually separate. */
export const GALAXY_GAP = 46
/** Children counts up to this are ordered by exhaustive search; above it, barycentre start + pairwise swaps. */
const EXHAUSTIVE_MAX = 5

const at = <T>(xs: T[], d: number) => xs[Math.min(d, xs.length - 1)]
export const rad = (depth: number) => at(RAD, depth)

type T = {
  n: LNode
  kids: T[]
  rho: number // radius of the disk that holds the whole subtree, centred on the node
  ringR: number
  ext: Map<number, number> // child id -> angular extent on the ring
}

/** Children keep the order they have in `nodes` (the graph lists siblings by `ord`). */
function buildTrees(nodes: LNode[]): Map<number, T> {
  const byId = new Map<number, T>()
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

/** Angles for children in a given order. Full circle: slack spread evenly from `rot`. Fan: packed and centred on `dir`. */
function slotAngles(order: T[], ext: Map<number, number>, full: boolean, dir: number, rot: number): number[] {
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

const pairKey = (a: number, b: number) => (a < b ? `${a}|${b}` : `${b}|${a}`)

/**
 * Choose the circular (or fan) order of a node's children, and for a full circle its rotation, minimising
 *   sum_i sum_{links leaving subtree(i)} w (1 - cos(theta_i - phi))   (point toward what you link to)
 * + sum_{i<j} W_ij (1 - cos(theta_i - theta_j))                        (linked siblings sit together)
 * Exhaustive for <= EXHAUSTIVE_MAX children, otherwise barycentre start + pairwise-swap hill climbing.
 */
function orderKids(t: T, full: boolean, dir: number, prefs: Map<number, Pref[]>, W: Map<string, number>): { order: T[]; rot: number } {
  const kids = t.kids
  const k = kids.length
  const hasSib = W.size > 0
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
          const w = W.get(pairKey(order[i].n.id, order[j].n.id))
          if (w) c += w * (1 - Math.cos(th[i] - th[j]))
        }
    return { c, rot }
  }

  if (k <= EXHAUSTIVE_MAX) {
    let best = { c: Infinity, rot: 0 }
    let bestOrder = kids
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
    perm(full ? kids.slice(1) : kids.slice(), 0)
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

/** anc: each node's chain to the root (self first). byNode: the links touching each node's subtree. */
type LinkIndex = { anc: Map<number, number[]>; byNode: Map<number, LLink[]> }

function indexLinks(nodes: LNode[], links: LLink[]): LinkIndex {
  const parent = new Map(nodes.map(n => [n.id, n.parent]))
  const anc = new Map<number, number[]>()
  const chain = (id: number): number[] => {
    const hit = anc.get(id)
    if (hit) return hit
    const out: number[] = []
    let c: number | null | undefined = id
    while (c != null) {
      out.push(c)
      c = parent.get(c)
    }
    anc.set(id, out)
    return out
  }
  const byNode = new Map<number, LLink[]>()
  for (const l of links)
    for (const end of [l.a, l.b])
      for (const a of chain(end)) {
        const list = byNode.get(a)
        if (list) list.push(l)
        else byNode.set(a, [l])
      }
  for (const n of nodes) chain(n.id)
  return { anc, byNode }
}

/** Position of the deepest ancestor-or-self of `id` that is already placed. */
function bestKnown(id: number, idx: LinkIndex, pos: Positions): XY | null {
  for (const a of idx.anc.get(id) ?? []) {
    const p = pos.get(a)
    if (p) return p
  }
  return null
}

/** Order and place the children of t (t is already placed). */
function placeKids(t: T, dir: number, pos: Positions, idx: LinkIndex, useLinks: boolean) {
  if (!t.kids.length) return
  const full = at(SPAN, t.n.depth) >= 2 * Math.PI - 1e-6
  const p = pos.get(t.n.id)!
  const prefs = new Map<number, Pref[]>()
  const W = new Map<string, number>()
  if (useLinks) {
    const childOf = (id: number): number | undefined => {
      const ch = idx.anc.get(id)
      if (!ch) return undefined
      const i = ch.indexOf(t.n.id)
      return i > 0 ? ch[i - 1] : undefined
    }
    for (const l of idx.byNode.get(t.n.id) ?? []) {
      const ca = childOf(l.a)
      const cb = childOf(l.b)
      if (ca !== undefined && cb !== undefined) {
        if (ca !== cb) W.set(pairKey(ca, cb), (W.get(pairKey(ca, cb)) ?? 0) + 1)
        continue
      }
      const [inside, other] = ca !== undefined ? [ca, l.b] : [cb!, l.a]
      const q = bestKnown(other, idx, pos)
      if (!q || (q.x === p.x && q.y === p.y)) continue
      const list = prefs.get(inside)
      const pref = { phi: Math.atan2(q.y - p.y, q.x - p.x), w: 1 }
      if (list) list.push(pref)
      else prefs.set(inside, [pref])
    }
  }
  const { order, rot } = orderKids(t, full, dir, prefs, W)
  const th = slotAngles(order, t.ext, full, dir, rot)
  order.forEach((k, i) => pos.set(k.n.id, { x: p.x + t.ringR * Math.cos(th[i]), y: p.y + t.ringR * Math.sin(th[i]) }))
  t.kids = order
}

/** Top-down, breadth-first, so that when a level is ordered every shallower node is placed (link targets are known). */
function placeBFS(root: T, rootPos: XY, rootDir: number, pos: Positions, idx: LinkIndex, useLinks: boolean) {
  pos.set(root.n.id, rootPos)
  const dirOf = new Map<number, number>([[root.n.id, rootDir]])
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

/** Full layout from scratch, used only when nothing is placed yet. `lib` must contain the core. */
export function layoutAll(lib: Library): Positions {
  const trees = buildTrees(lib.nodes)
  const root = trees.get(CORE)!
  measure(root)
  const pos: Positions = new Map()
  placeBFS(root, { x: 0, y: 0 }, -Math.PI / 2, pos, indexLinks(lib.nodes, lib.links), true)
  return pos
}

// ---------------------------------------------------------------- incremental insertion

export type InsertStats = {
  ms: number
  /** New subtrees placed (a new node whose parent was already placed, with its new descendants). */
  subtrees: number
  candidates: number
  /** Subtrees for which no candidate within 3.2x of the parent's ring was free, so the search widened. */
  widened: number
  /** Smallest clearance of a placed subtree to what was there before (>= 0: no overlap). */
  minClearance: number
}

type Ex = { x: number; y: number; r: number; subject: number }

/** Radius factors (of the parent's ring) searched for a subtree under a non-core parent before widening. */
const RING_FACTORS = [1, 1.12, 1.25, 1.4, 1.6, 1.85, 2.2, 2.6, 3.2]

/**
 * Place the nodes of `lib` that `pos` lacks without moving any node `pos` has (`pos` must contain the core).
 * For each new subtree (a new node whose parent is placed, parents' subtrees first; a placed node inside it stays where
 * it is, as an obstacle, and new nodes under it form subtrees of their own):
 *   1. lay it out locally with the same balloon rules;
 *   2. search candidate anchor points (the parent's ring x {1..3.2} within its fan +-0.25 rad in 3-degree steps; for a
 *      new subject, a polar grid around the core) for a rigid placement whose every node clears every existing node by
 *      the collision radii + 6 (+ GALAXY_GAP across subjects);
 *   3. take the feasible candidate with the lowest cost: distance from the parent's ring + angle off outward + mean
 *      distance to what it links to;
 *   4. if none is feasible, widen the radius (x1.25 per step) until one is. At `reach` every candidate is feasible (the
 *      whole subtree lies beyond every existing node), so the search always ends.
 */
export function insert(lib: Library, pos: Positions): { pos: Positions; stats: InsertStats } {
  const t0 = performance.now()
  const out: Positions = new Map(pos)
  const trees = buildTrees(lib.nodes)
  for (const t of trees.values()) if (!pos.has(t.n.id)) t.kids = t.kids.filter(k => !pos.has(k.n.id))
  const idx = indexLinks(lib.nodes, lib.links)
  const byId = new Map(lib.nodes.map(n => [n.id, n]))
  const roots = lib.nodes
    .filter(n => !pos.has(n.id) && n.parent !== null && pos.has(n.parent))
    .sort((a, b) => a.depth - b.depth)
  let candidates = 0
  let widened = 0
  let minClear = Infinity

  for (const rn of roots) {
    const t = trees.get(rn.id)!
    measure(t)
    const parent = trees.get(rn.parent!)!
    const pp = out.get(parent.n.id)!
    const gp = parent.n.parent !== null ? out.get(parent.n.parent) : undefined
    const outward = gp ? Math.atan2(pp.y - gp.y, pp.x - gp.x) : -Math.PI / 2
    // the parent's current ring radius = median distance to its placed children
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

    const existing: Ex[] = []
    let far = 0
    for (const [id, p] of out) {
      const n = byId.get(id)
      if (!n) continue
      existing.push({ x: p.x, y: p.y, r: rad(n.depth), subject: n.subject })
      far = Math.max(far, Math.hypot(p.x - pp.x, p.y - pp.y))
    }
    const qt: Quadtree<Ex> = quadtree<Ex>().x(d => d.x).y(d => d.y).addAll(existing)
    /** Smallest gap between the subtree placed at (cx, cy) rotated by th and any existing node; stops early below `limit`. */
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
        const R = r + RAD[0] + GALAXY_GAP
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

    const linkCost = (cx: number, cy: number, norm: number) =>
      targets.length ? targets.reduce((s, q) => s + Math.hypot(q.x - cx, q.y - cy), 0) / targets.length / norm : 0
    type Cand = { cx: number; cy: number; th: number; score: number; clear: number }
    const isSubject = parent.n.id === CORE
    const span = at(SPAN, parent.n.depth)
    const angStep = isSubject ? (2 * Math.PI) / 180 : Math.PI / 60
    const a0 = isSubject ? -Math.PI : outward - span / 2 - 0.25
    const a1 = isSubject ? Math.PI : outward + span / 2 + 0.25
    /** The cheapest feasible candidate on the circle of radius r, or `best` if none beats it. */
    const search = (r: number, best: Cand | null): Cand | null => {
      for (let a = a0; a <= a1 + 1e-9; a += angStep) {
        candidates++
        const cx = pp.x + r * Math.cos(a)
        const cy = pp.y + r * Math.sin(a)
        const off = Math.abs(Math.atan2(Math.sin(a - outward), Math.cos(a - outward)))
        const score = r / ring + (isSubject ? 0 : 0.35 * off) + 1.2 * linkCost(cx, cy, ring * 3)
        if (best && score >= best.score) continue
        const clear = clearance(cx, cy, a, 0)
        if (clear >= 0) best = { cx, cy, th: a, score, clear }
      }
      return best
    }
    const radii = isSubject ? Array.from({ length: 16 }, (_, i) => ring + i * 0.35 * t.rho) : RING_FACTORS.map(f => ring * f)
    let best: Cand | null = null
    for (const r of radii) best = search(r, best)
    if (!best) {
      widened++
      const reach = far + t.rho + 2 * RAD[0] + GALAXY_GAP + 1
      let r = radii[radii.length - 1]
      while (!best) {
        r = Math.min(r * 1.25, reach)
        best = search(r, best)
      }
    }
    minClear = Math.min(minClear, best.clear)
    const c = Math.cos(best.th)
    const s = Math.sin(best.th)
    for (const id of members) {
      const lp = local.get(id)!
      out.set(id, { x: best.cx + lp.x * c - lp.y * s, y: best.cy + lp.x * s + lp.y * c })
    }
  }
  return { pos: out, stats: { ms: performance.now() - t0, subtrees: roots.length, candidates, widened, minClearance: minClear } }
}

// ---------------------------------------------------------------- subject hues

/** Hue angle of each subject colour: 8 base hues (0-7), then 4 paler variants (8-11). Yellow is kept for selection. */
const HUE_DEG = [5, 35, 100, 165, 195, 230, 275, 310, 25, 90, 195, 345]
export const HUE_COUNT = HUE_DEG.length

const hueDist = (a: number, b: number) => {
  const d = Math.abs(HUE_DEG[a] - HUE_DEG[b]) % 360
  return Math.min(d, 360 - d)
}

/**
 * A subject (top-level node) at its galaxy position. hue: its stored colour, or null. inherit: for a new umbrella, the
 * hue of its largest adopted subject (decision 22), else null.
 */
export type HueSubject = { id: number; x: number; y: number; hue: number | null; inherit: number | null }

/**
 * Colours for the subjects that have none; a subject's hue is chosen once and then stored with it. A new umbrella
 * takes its inherited hue. On a first layout (no subject coloured yet, at most 8 new ones), walk the subjects in ring
 * order stepping through the 8 base hues with stride 3, so neighbours are >= 60 degrees apart. Otherwise each new
 * subject takes the unused hue farthest (in hue angle) from its 3 nearest coloured galaxies, preferring base hues;
 * once all 12 are used, hues repeat.
 */
export function assignHues(subjects: HueSubject[]): Map<number, number> {
  const out = new Map<number, number>()
  const current = new Map<number, number>()
  for (const s of subjects) if (s.hue !== null) current.set(s.id, s.hue)
  for (const s of subjects)
    if (s.hue === null && s.inherit !== null) {
      out.set(s.id, s.inherit)
      current.set(s.id, s.inherit)
    }
  const fresh = subjects.filter(s => !current.has(s.id))
  if (current.size === 0 && fresh.length <= 8) {
    fresh
      .slice()
      .sort((a, b) => Math.atan2(a.y, a.x) - Math.atan2(b.y, b.x))
      .forEach((s, i) => out.set(s.id, (i * 3) % 8))
    return out
  }
  for (const s of fresh) {
    const near = subjects
      .filter(o => o !== s && current.has(o.id))
      .map(o => ({ h: current.get(o.id)!, d: Math.hypot(o.x - s.x, o.y - s.y) }))
      .sort((a, b) => a.d - b.d)
      .slice(0, 3)
    const used = new Set(current.values())
    let best = 0
    let bestScore = -Infinity
    for (let h = 0; h < HUE_COUNT; h++) {
      const score = (used.has(h) ? -1000 : 0) + (h >= 8 ? -30 : 0) + Math.min(360, ...near.map(q => hueDist(h, q.h)))
      if (score > bestScore) {
        bestScore = score
        best = h
      }
    }
    out.set(s.id, best)
    current.set(s.id, best)
  }
  return out
}
