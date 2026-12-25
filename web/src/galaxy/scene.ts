// Render model: palette, stage styling, semantic-zoom rules, the label placer, and Canvas2D drawing of labels and cards.
import { LEARNING_STAGE_LABEL, type Graph, type GraphNode, type Stage } from '../api.ts'
import { CORE, RAD, type Positions, type XY } from './layout.ts'
import { subjectOf } from './place.ts'

export const C = {
  chrome: '#141617',
  surface: '#1d2021',
  line: '#3c3836',
  text: '#EBDBB2',
  text2: '#BDAE93',
  text3: '#928374',
  yellow: '#D8A657',
  teal: '#89B482',
  green: '#A9B665',
  brass: '#B08D57',
  grayD: '#504945',
}
/**
 * Subject colours by hue index, in hue-angle order: manim constants that stay distinct on the chrome (RED_C, GOLD_C,
 * GREEN_C, TEAL_C, BLUE_C, PURPLE_A, PINK) plus a periwinkle, then four paler repeats. Brass is reserved for the
 * selection and the hover path ("you are here").
 */
export const HUES = ['#FC6255', '#F0AC5F', '#83C167', '#5CD0B3', '#58C4DD', '#8C9EFF', '#CAA3E8', '#D147BD', '#FF862F', '#C9E2AE', '#C7E9F1', '#EC92AB']

/** Star brightness grows with the stage; learned and later get a white core, mastered a wide halo. */
export const BRIGHT: Record<Stage, number> = { new: 0.42, started: 0.62, learned: 0.82, practiced: 1, mastered: 1 }
export const WHITE_CORE: Record<Stage, boolean> = { new: false, started: false, learned: true, practiced: true, mastered: true }
/** Topics compete for label space in this order within their tier: in progress first, then done, then new. */
const STAGE_RANK: Record<Stage, number> = { started: 3, learned: 2, practiced: 2, mastered: 2, new: 0 }

export const FONT_MONO = 'ui-monospace, "SFMono-Regular", Menlo, monospace'
export const FONT_SANS = '"Geist Variable", system-ui, sans-serif'

/** Subject labels are tracked out like the Vangelis wordmark (em); the canvas adds it after every character. */
const SUBJECT_TRACK = 0.04

/** A drawn node. depth is the galaxy depth (0 core, 1 subject, 2 area, 3 topic, 4+ concept); color is its subject's. */
export type RNode = { id: number; title: string; parent: number | null; depth: number; subject: number; stage: Stage; x: number; y: number; kids: number[]; color: string }
export type TreeEdge = [RNode, RNode]
export type TreeEdgeGroup = { color: string; stroke: string; edges: TreeEdge[] }
export type Model = {
  nodes: RNode[]
  byId: Map<number, RNode>
  subjects: { id: number; cx: number; cy: number; r: number; color: string }[]
  treeEdges: TreeEdge[]
  /** Spokes from the virtual core to top-level subjects (drawn dashed). */
  coreEdges: TreeEdge[]
  /** Non-core tree edges pre-grouped by subject colour with their cached stroke string. */
  treeEdgesByColor: TreeEdgeGroup[]
  links: [RNode, RNode][]
  /** Adjacent linked node ids per node, so hover highlight avoids scanning all links each frame. */
  linkNeighbors: Map<number, number[]>
  /** Links incident on each node in original [src, dst] order so hover arcs match the base link curvature. */
  linksByNode: Map<number, [RNode, RNode][]>
  /** Links between subjects aggregated per subject pair: what the far zoom draws instead of individual links. */
  subjectLinks: { a: RNode; b: RNode; count: number }[]
}

export function buildModel(g: Graph, pos: Positions, subjectHue: Map<number, number>): Model {
  const subject = subjectOf(g)
  const byId = new Map<number, RNode>()
  byId.set(CORE, { id: CORE, title: 'Library', parent: null, depth: 0, subject: -1, stage: 'new', ...pos.get(CORE)!, kids: [], color: C.text })
  for (const n of g.nodes) {
    const s = subject.get(n.id)!
    const color = HUES[subjectHue.get(s)! % HUES.length]
    byId.set(n.id, { id: n.id, title: n.title, parent: n.parent_id ?? CORE, depth: n.depth + 1, subject: s, stage: n.stage, ...pos.get(n.id)!, kids: [], color })
  }
  const nodes = [...byId.values()]
  const treeEdges: TreeEdge[] = []
  const coreEdges: TreeEdge[] = []
  const byColor = new Map<string, TreeEdge[]>()
  for (const n of nodes)
    if (n.parent !== null) {
      const p = byId.get(n.parent)!
      p.kids.push(n.id)
      const edge: TreeEdge = [p, n]
      treeEdges.push(edge)
      if (p.depth === 0) {
        coreEdges.push(edge)
      } else {
        let group = byColor.get(n.color)
        if (!group) {
          group = []
          byColor.set(n.color, group)
        }
        group.push(edge)
      }
    }
  const treeEdgesByColor: TreeEdgeGroup[] = []
  for (const [color, edges] of byColor) treeEdgesByColor.push({ color, stroke: rgba(color, 0.26), edges })

  const links = g.links.map(l => [byId.get(l.src_id)!, byId.get(l.dst_id)!] as [RNode, RNode])
  const neighborSets = new Map<number, Set<number>>()
  const linksByNode = new Map<number, [RNode, RNode][]>()
  const recordLink = (id: number, other: number, edge: [RNode, RNode]) => {
    let set = neighborSets.get(id)
    if (!set) {
      set = new Set()
      neighborSets.set(id, set)
    }
    set.add(other)
    let list = linksByNode.get(id)
    if (!list) {
      list = []
      linksByNode.set(id, list)
    }
    list.push(edge)
  }
  for (const edge of links) {
    const [a, b] = edge
    recordLink(a.id, b.id, edge)
    if (b.id !== a.id) recordLink(b.id, a.id, edge)
  }
  const linkNeighbors = new Map<number, number[]>()
  for (const [id, set] of neighborSets) linkNeighbors.set(id, [...set])

  const radius = new Map<number, number>()
  for (const n of nodes)
    if (n.depth > 1) {
      const s = byId.get(n.subject)!
      radius.set(s.id, Math.max(radius.get(s.id) ?? 0, Math.hypot(n.x - s.x, n.y - s.y)))
    }
  const subjects = nodes.filter(n => n.depth === 1).map(s => ({ id: s.id, cx: s.x, cy: s.y, r: (radius.get(s.id) ?? 0) + 30, color: s.color }))
  const agg = new Map<string, { a: RNode; b: RNode; count: number }>()
  for (const [x, y] of links) {
    if (x.subject === y.subject) continue
    const [a, b] = x.subject < y.subject ? [x.subject, y.subject] : [y.subject, x.subject]
    const k = `${a}|${b}`
    const e = agg.get(k)
    if (e) e.count++
    else agg.set(k, { a: byId.get(a)!, b: byId.get(b)!, count: 1 })
  }
  return { nodes, byId, subjects, treeEdges, coreEdges, treeEdgesByColor, links, linkNeighbors, linksByNode, subjectLinks: [...agg.values()] }
}

/**
 * Search nodes by title and summary, ranked: title prefix -> title word-start -> title substring -> summary match;
 * ties break by shallower depth, then shorter title. Returns all matches so callers can show a total count.
 */
export function matchNodes(nodes: readonly GraphNode[], query: string): GraphNode[] {
  const q = query.trim().toLowerCase()
  if (!q) return []
  const scored: { n: GraphNode; s: number }[] = []
  for (const n of nodes) {
    const t = n.title.toLowerCase()
    const sum = (n.summary ?? '').toLowerCase()
    const s = t.startsWith(q) ? 0 : t.includes(' ' + q) ? 1 : t.includes(q) ? 2 : sum.includes(q) ? 3 : -1
    if (s >= 0) scored.push({ n, s })
  }
  scored.sort((a, b) => a.s - b.s || a.n.depth - b.n.depth || a.n.title.length - b.n.title.length)
  return scored.map(x => x.n)
}

/** The node and its ancestors up to the core. */
export function pathToCore(m: Model, id: number): number[] {
  const out: number[] = []
  for (let c = m.byId.get(id); c; c = c.parent === null ? undefined : m.byId.get(c.parent)) out.push(c.id)
  return out
}

// ---------------------------------------------------------------- semantic zoom
// k = screen px per world unit. Thresholds follow the on-screen spacing of each level (area ring ~155 u, topic
// spacing ~40 u), so they hold for any library size.
export const smooth = (a: number, b: number, x: number) => {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)))
  return t * t * (3 - 2 * t)
}
export type Zoom = { k: number; subjectLabel: number; areaLabel: number; topicLabel: number; card: number; conceptLabel: number; nebula: number; links: number }
export function zoomLevels(k: number): Zoom {
  return {
    k,
    subjectLabel: 1 - 0.55 * smooth(1.2, 2.2, k),
    areaLabel: smooth(0.5, 0.7, k),
    topicLabel: smooth(1.15, 1.45, k),
    card: smooth(2.3, 2.6, k),
    conceptLabel: smooth(3.2, 3.8, k),
    nebula: 1 - 0.6 * smooth(0.8, 2.5, k),
    links: smooth(0.45, 0.8, k),
  }
}
/** Star radius on screen: proportional to its world radius, clamped per level so far stars stay visible and near ones small. */
export function starPx(depth: number, k: number): number {
  const d = Math.min(depth, 5)
  const min = [5, 3.2, 1.8, 1.1, 0.8, 0.7][d]
  const max = [14, 16, 9, 6, 4.5, 4][d]
  return Math.max(min, Math.min(max, RAD[d] * k * 0.55))
}

// ---------------------------------------------------------------- label placement
export type Rect = { x: number; y: number; w: number; h: number }
/** Clear space kept to either side of a label, so two titles side by side never read as one line. */
const LABEL_GAP = 8
/** Greedy, priority-ordered placement with a uniform grid for collision tests: a label is shown only where it fits. */
export class LabelGrid {
  private cells = new Map<number, Rect[]>()
  private cell = 96
  private keys(r: Rect): number[] {
    const out: number[] = []
    const c = this.cell
    for (let gx = Math.floor(r.x / c); gx <= Math.floor((r.x + r.w) / c); gx++)
      for (let gy = Math.floor(r.y / c); gy <= Math.floor((r.y + r.h) / c); gy++) out.push(gx * 73856093 + gy * 19349663)
    return out
  }
  fits(r: Rect): boolean {
    const x0 = r.x - LABEL_GAP
    const x1 = r.x + r.w + LABEL_GAP
    for (const k of this.keys({ x: x0, y: r.y, w: x1 - x0, h: r.h }))
      for (const o of this.cells.get(k) ?? []) if (x0 < o.x + o.w && x1 > o.x && r.y < o.y + o.h && r.y + r.h > o.y) return false
    return true
  }
  add(r: Rect) {
    for (const k of this.keys(r)) {
      const a = this.cells.get(k)
      if (a) a.push(r)
      else this.cells.set(k, [r])
    }
  }
  /** Add the first rectangle that fits; its index, or -1. */
  tryAdd(rs: Rect[]): number {
    for (let i = 0; i < rs.length; i++)
      if (this.fits(rs[i])) {
        this.add(rs[i])
        return i
      }
    return -1
  }
}

export const MAX_TEXT_CACHE = 4096
const widthCache = new Map<string, number>()
const ellipsizeCache = new Map<string, string>()

/** Forget measured widths and truncated strings (after the web fonts load, the fallback font's widths are wrong). */
export const clearTextWidths = () => {
  widthCache.clear()
  ellipsizeCache.clear()
}

export function textW(ctx: CanvasRenderingContext2D, font: string, text: string): number {
  const key = font + '\u0000' + text
  let w = widthCache.get(key)
  if (w === undefined) {
    if (widthCache.size >= MAX_TEXT_CACHE) widthCache.clear()
    ctx.font = font
    w = ctx.measureText(text).width
    widthCache.set(key, w)
  }
  return w
}

export type Label = {
  n: RNode
  kind: 'subject' | 'area' | 'topic' | 'card' | 'concept'
  x: number
  y: number
  w: number
  h: number
  alpha: number
  font: string
  /** Letter spacing in px (drawn with ctx.letterSpacing and counted in w). */
  track: number
}

const CARD_SUB_FONT = `400 10px ${FONT_MONO}`
/** Card shape: flat, square-shouldered (docs/design.md: containers 4px, small marks 2px). */
const CARD_RADIUS = 3

/**
 * Which labels and cards to draw at this camera, around the `reserved` boxes (the ghost). Priority: forced (hover path,
 * selection) > subjects > areas > topics (in progress, then done, then new) > concepts; within a tier, nodes nearer
 * the screen centre win.
 */
export function placeLabels(ctx: CanvasRenderingContext2D, m: Model, toScreen: (n: RNode) => XY, W: number, H: number, z: Zoom, forced: Set<number>, reserved: Rect[]): Label[] {
  const grid = new LabelGrid()
  for (const r of reserved) grid.add(r)
  const out: Label[] = []
  type Cand = { n: RNode; s: XY; tier: number; d: number }
  const cands: Cand[] = []
  for (const n of m.nodes) {
    if (n.depth === 0) continue
    const s = toScreen(n)
    if (s.x < -260 || s.y < -80 || s.x > W + 260 || s.y > H + 80) continue
    const f = forced.has(n.id)
    let tier: number
    if (n.depth === 1) tier = 90
    else if (n.depth === 2) tier = z.areaLabel > 0.02 || f ? 80 : -1
    else if (n.depth === 3) tier = z.topicLabel > 0.02 || f ? 60 + STAGE_RANK[n.stage] : -1
    else tier = z.conceptLabel > 0.02 || f ? 40 : -1
    if (tier < 0) continue
    if (f) tier += 100
    cands.push({ n, s, tier, d: Math.hypot(s.x - W / 2, s.y - H / 2) })
  }
  cands.sort((a, b) => b.tier - a.tier || a.d - b.d)
  // reserve the subject core stars so labels do not cover them
  for (const c of cands) if (c.n.depth === 1) grid.add({ x: c.s.x - 8, y: c.s.y - 8, w: 16, h: 16 })

  for (const c of cands) {
    const { n, s } = c
    const f = forced.has(n.id)
    const r = starPx(n.depth, z.k)
    if (n.depth === 1) {
      const size = z.k < 0.35 ? 15 : z.k < 1.2 ? 17 : 19
      const font = `600 ${size}px ${FONT_MONO}`
      const track = size * SUBJECT_TRACK
      const w = textW(ctx, font, n.title) + track * n.title.length
      const h = size + 4
      const rs = [
        { x: s.x - w / 2, y: s.y + r + 6, w, h },
        { x: s.x - w / 2, y: s.y - r - 6 - h, w, h },
      ]
      const i = grid.tryAdd(rs)
      if (i >= 0) out.push({ n, kind: 'subject', ...rs[i], alpha: f ? 1 : z.subjectLabel, font, track })
      continue
    }
    if (n.depth === 3 && z.card > 0.02) {
      const font = `500 12.5px ${FONT_MONO}`
      const tw = Math.min(Math.max(textW(ctx, font, n.title), textW(ctx, CARD_SUB_FONT, LEARNING_STAGE_LABEL[n.stage])), 168)
      const w = tw + 40
      const h = 40
      const rs = [
        { x: s.x - 14, y: s.y - h / 2, w, h },
        { x: s.x - w + 14, y: s.y - h / 2, w, h },
      ]
      const i = grid.tryAdd(rs.map(q => ({ x: q.x - 3, y: q.y - 3, w: q.w + 6, h: q.h + 6 })))
      if (i >= 0) out.push({ n, kind: 'card', ...rs[i], alpha: f ? 1 : z.card, font, track: 0 })
      else {
        // no room for a card: a plain label if one fits
        const lf = `500 12px ${FONT_SANS}`
        const lw = textW(ctx, lf, n.title)
        const q = [
          { x: s.x + r + 5, y: s.y - 8, w: lw, h: 16 },
          { x: s.x - r - 5 - lw, y: s.y - 8, w: lw, h: 16 },
        ]
        const j = grid.tryAdd(q)
        if (j >= 0) out.push({ n, kind: 'topic', ...q[j], alpha: f ? 1 : z.topicLabel, font: lf, track: 0 })
      }
      continue
    }
    const kind = n.depth === 2 ? 'area' : n.depth === 3 ? 'topic' : 'concept'
    const size = kind === 'area' ? 13 : kind === 'topic' ? 12 : 11
    const font = kind === 'area' ? `500 ${size}px ${FONT_MONO}` : `${kind === 'topic' ? 500 : 400} ${size}px ${FONT_SANS}`
    const w = textW(ctx, font, n.title)
    const h = size + 4
    const rs =
      kind === 'area'
        ? [
            { x: s.x - w / 2, y: s.y + r + 4, w, h },
            { x: s.x - w / 2, y: s.y - r - 4 - h, w, h },
            { x: s.x + r + 6, y: s.y - h / 2, w, h },
            { x: s.x - r - 6 - w, y: s.y - h / 2, w, h },
          ]
        : [
            { x: s.x + r + 5, y: s.y - h / 2, w, h },
            { x: s.x - r - 5 - w, y: s.y - h / 2, w, h },
            { x: s.x - w / 2, y: s.y + r + 3, w, h },
          ]
    const i = grid.tryAdd(rs.map(q => ({ x: q.x - 2, y: q.y - 1, w: q.w + 4, h: q.h + 2 })))
    if (i >= 0) {
      const a = f ? 1 : kind === 'area' ? z.areaLabel : kind === 'topic' ? z.topicLabel : z.conceptLabel
      out.push({ n, kind, ...rs[i], alpha: a, font, track: 0 })
    }
  }
  return out
}

export function ellipsize(ctx: CanvasRenderingContext2D, font: string, text: string, max: number): string {
  const key = `${font}\u0000${max}\u0000${text}`
  const cached = ellipsizeCache.get(key)
  if (cached !== undefined) return cached
  if (ellipsizeCache.size >= MAX_TEXT_CACHE) ellipsizeCache.clear()
  let out: string
  if (textW(ctx, font, text) <= max) {
    out = text
  } else {
    let lo = 0
    let hi = text.length
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1
      if (textW(ctx, font, text.slice(0, mid) + '…') <= max) lo = mid
      else hi = mid - 1
    }
    out = text.slice(0, lo) + '…'
  }
  ellipsizeCache.set(key, out)
  return out
}

const LABEL_HALO = 'rgba(10, 11, 14, 0.85)'
const cardStrokeCache = new Map<string, string>()
const subjectColorCache = new Map<string, string>()
const areaColorCache = new Map<string, string>()

function cardStroke(color: string): string {
  let s = cardStrokeCache.get(color)
  if (!s) {
    s = rgba(color, 0.3)
    cardStrokeCache.set(color, s)
  }
  return s
}

function subjectColor(color: string): string {
  let s = subjectColorCache.get(color)
  if (!s) {
    s = mix(color, C.text, 0.35)
    subjectColorCache.set(color, s)
  }
  return s
}

function areaColor(color: string): string {
  let s = areaColorCache.get(color)
  if (!s) {
    s = mix(color, C.text, 0.6)
    areaColorCache.set(color, s)
  }
  return s
}

/** Stage glyph (the legend draws the same in CSS): new hollow grey; started half teal; learned solid green;
 * practiced solid green with an outer ring; mastered solid yellow with an outer ring. */
export function drawGlyph(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, stage: Stage) {
  const color = stage === 'new' ? C.grayD : stage === 'started' ? C.teal : stage === 'mastered' ? C.yellow : C.green
  ctx.lineWidth = 1.4
  ctx.strokeStyle = color
  ctx.fillStyle = color
  ctx.beginPath()
  ctx.arc(x, y, r, 0, Math.PI * 2)
  ctx.stroke()
  if (stage === 'started') {
    ctx.beginPath()
    ctx.arc(x, y, r, -Math.PI / 2, Math.PI / 2)
    ctx.closePath()
    ctx.fill()
  } else if (stage !== 'new') {
    ctx.beginPath()
    ctx.arc(x, y, r, 0, Math.PI * 2)
    ctx.fill()
  }
  if (stage === 'practiced' || stage === 'mastered') {
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.arc(x, y, r + 2.6, 0, Math.PI * 2)
    ctx.stroke()
  }
}

/** Draw the labels and cards placeLabels chose. `hi`: ids on the hover path and its links (drawn in brass). */
export function drawLabels(ctx: CanvasRenderingContext2D, placed: Label[], hi: Set<number> | null, selected: number | null) {
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'left'
  for (const p of placed) {
    const on = hi?.has(p.n.id) ?? false
    const a = p.alpha * (hi && !on ? 0.3 : 1)
    if (a <= 0.01) continue
    ctx.globalAlpha = a
    if (p.kind === 'card') {
      const sel = selected === p.n.id
      ctx.fillStyle = C.surface
      ctx.beginPath()
      ctx.roundRect(p.x + 0.5, p.y + 0.5, p.w - 1, p.h - 1, CARD_RADIUS)
      ctx.fill()
      ctx.lineWidth = sel ? 1.5 : 1
      ctx.strokeStyle = sel || on ? C.brass : cardStroke(p.n.color)
      ctx.stroke()
      drawGlyph(ctx, p.x + 15, p.y + 14, 5, p.n.stage)
      ctx.font = p.font
      ctx.fillStyle = p.n.stage === 'new' ? C.text2 : C.text
      ctx.fillText(ellipsize(ctx, p.font, p.n.title, p.w - 38), p.x + 27, p.y + 14.5)
      ctx.font = CARD_SUB_FONT
      ctx.fillStyle = C.text3
      ctx.fillText(LEARNING_STAGE_LABEL[p.n.stage], p.x + 27, p.y + 29)
      continue
    }
    ctx.font = p.font
    ctx.letterSpacing = `${p.track}px`
    ctx.lineJoin = 'round'
    ctx.lineWidth = 3
    ctx.strokeStyle = LABEL_HALO
    ctx.strokeText(p.n.title, p.x, p.y + p.h / 2)
    ctx.fillStyle = on ? C.brass : p.kind === 'subject' ? subjectColor(p.n.color) : p.kind === 'area' ? areaColor(p.n.color) : p.kind === 'topic' ? C.text : C.text2
    ctx.fillText(p.n.title, p.x, p.y + p.h / 2)
    ctx.letterSpacing = '0px'
  }
  ctx.globalAlpha = 1
}

// ---------------------------------------------------------------- colours
export function hexRgb(h: string): [number, number, number] {
  const v = parseInt(h.slice(1), 16)
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255]
}
export function mix(a: string, b: string, t: number): string {
  const x = hexRgb(a)
  const y = hexRgb(b)
  return `rgb(${Math.round(x[0] * (1 - t) + y[0] * t)},${Math.round(x[1] * (1 - t) + y[1] * t)},${Math.round(x[2] * (1 - t) + y[2] * t)})`
}
export const rgba = (h: string, a: number) => {
  const [r, g, b] = hexRgb(h)
  return `rgba(${r},${g},${b},${a})`
}

// ---------------------------------------------------------------- spawn animation
/**
 * Placed nodes fly from `from` to their place, each after its delay (ms after t0), over dur ms. New nodes fade in on
 * the way; `moved` nodes (a subtree re-placed after a move) stay visible.
 */
export type Spawn = { from: Map<number, XY>; delay: Map<number, number>; moved: Set<number>; t0: number; dur: number }
export const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3)
/** Position and appearance (0..1) of a node at time `now` while it spawns. */
export function spawnState(sp: Spawn | null, id: number, x: number, y: number, now: number): { x: number; y: number; a: number } {
  const f = sp?.from.get(id)
  if (!sp || !f) return { x, y, a: 1 }
  const t = Math.max(0, Math.min(1, (now - sp.t0 - (sp.delay.get(id) ?? 0)) / sp.dur))
  const e = easeOutCubic(t)
  return { x: f.x + (x - f.x) * e, y: f.y + (y - f.y) * e, a: sp.moved.has(id) ? 1 : t }
}
export function spawnDone(sp: Spawn, now: number) {
  let maxDelay = 0
  for (const d of sp.delay.values()) maxDelay = Math.max(maxDelay, d)
  return now - sp.t0 > sp.dur + maxDelay + 50
}
