// Render model shared by every renderer: palette, semantic-zoom rules, the label placer, and Canvas2D drawing
// for labels/cards (used by the canvas renderer and as sigma's overlay).
import type { GNode, Library, NodeState } from './data.ts'
import { RAD, type Positions, type XY } from './layout.ts'

export const C = {
  chrome: '#0e1117',
  surface: '#141922',
  surface2: '#1b212b',
  line: '#2a313c',
  text: '#ECE7E2',
  text2: '#bbbbbb',
  text3: '#888888',
  blue: '#58C4DD',
  yellow: '#F7D96F',
  teal: '#5CD0B3',
  green: '#83C167',
  grayD: '#444444',
}
/**
 * Subject hues, in hue-angle order: manim constants where they stay distinct on #0e1117 (RED_C, GOLD_C, GREEN_C, TEAL_C,
 * BLUE_C, PURPLE_A, PINK) plus a periwinkle; YELLOW is reserved for selection and the hover path. The last four are
 * paler repeats used only after the first eight are taken.
 */
export const HUES = ['#FC6255', '#F0AC5F', '#83C167', '#5CD0B3', '#58C4DD', '#8C9EFF', '#CAA3E8', '#D147BD', '#FF862F', '#C9E2AE', '#C7E9F1', '#EC92AB']
const HUE_DEG = [5, 35, 100, 165, 195, 230, 275, 310, 25, 90, 195, 345]
const subjectHue = new Map<number, number>()
export const hue = (s: number) => (s < 0 ? C.text : HUES[subjectHue.get(s) ?? s % HUES.length])
const hueDist = (a: number, b: number) => {
  const d = Math.abs(HUE_DEG[a] - HUE_DEG[b]) % 360
  return Math.min(d, 360 - d)
}

/**
 * A subject's hue is chosen once, when it is created, and then stored with it (it never changes, like its position).
 * Initial library: walk the subjects in ring order and step through the 8 base hues with stride 3, so neighbours are
 * >= 60 degrees apart. New subject: the unused hue farthest (in hue angle) from its 3 nearest galaxies.
 */
export function assignHues(lib: Library, pos: Positions) {
  const subs = lib.nodes.filter(n => n.depth === 1 && pos.has(n.id))
  const fresh = subs.filter(n => !subjectHue.has(n.subject))
  if (!fresh.length) return
  if (subjectHue.size === 0 && fresh.length <= 8) {
    const byAngle = fresh.slice().sort((a, b) => Math.atan2(pos.get(a.id)!.y, pos.get(a.id)!.x) - Math.atan2(pos.get(b.id)!.y, pos.get(b.id)!.x))
    byAngle.forEach((n, i) => subjectHue.set(n.subject, (i * 3) % 8))
    return
  }
  for (const n of fresh) {
    const p = pos.get(n.id)!
    const near = subs
      .filter(o => o !== n && subjectHue.has(o.subject))
      .map(o => ({ o, d: Math.hypot(pos.get(o.id)!.x - p.x, pos.get(o.id)!.y - p.y) }))
      .sort((a, b) => a.d - b.d)
      .slice(0, 3)
      .map(x => subjectHue.get(x.o.subject)!)
    const used = new Set(subjectHue.values())
    let best = 0
    let bestScore = -Infinity
    HUES.forEach((_, h) => {
      const score = (used.has(h) ? -1000 : 0) + (h >= 8 ? -30 : 0) + Math.min(360, ...near.map(q => hueDist(h, q)))
      if (score > bestScore) {
        bestScore = score
        best = h
      }
    })
    subjectHue.set(n.subject, best)
  }
}
export const STATE_COLOR: Record<NodeState, string> = { not_ready: C.grayD, ready: C.blue, in_progress: C.teal, learned: C.green }
export const STATE_LABEL: Record<NodeState, string> = { not_ready: 'Not started', ready: 'Ready', in_progress: 'In progress', learned: 'Learned' }
/** Star brightness grows with learning. */
export const BRIGHT: Record<NodeState, number> = { not_ready: 0.42, ready: 0.62, in_progress: 0.82, learned: 1 }

export const FONT_SERIF = '"Source Serif 4 Variable", Georgia, serif'
export const FONT_SANS = '"Figtree Variable", system-ui, sans-serif'

export type RNode = GNode & { x: number; y: number; kids: string[] }
export type Model = {
  lib: Library
  nodes: RNode[]
  byId: Map<string, RNode>
  subjects: { id: string; s: number; cx: number; cy: number; r: number; title: string }[]
  treeEdges: [RNode, RNode][]
  links: [RNode, RNode][]
  /** Cross-links aggregated per subject pair: what the far zoom draws instead of individual links. */
  subjectLinks: { a: RNode; b: RNode; count: number }[]
}

export function buildModel(lib: Library, pos: Positions): Model {
  const byId = new Map<string, RNode>()
  for (const n of lib.nodes) {
    const p = pos.get(n.id)
    if (!p) continue
    byId.set(n.id, { ...n, x: p.x, y: p.y, kids: [] })
  }
  for (const n of byId.values()) if (n.parent) byId.get(n.parent)?.kids.push(n.id)
  const nodes = [...byId.values()]
  const treeEdges: [RNode, RNode][] = []
  for (const n of nodes) if (n.parent && byId.has(n.parent)) treeEdges.push([byId.get(n.parent)!, n])
  const links = lib.links.filter(l => byId.has(l.a) && byId.has(l.b)).map(l => [byId.get(l.a)!, byId.get(l.b)!] as [RNode, RNode])
  const subjects = nodes
    .filter(n => n.depth === 1)
    .map(s => {
      let r = 0
      for (const n of nodes) if (n.subject === s.subject && n.depth > 1) r = Math.max(r, Math.hypot(n.x - s.x, n.y - s.y))
      return { id: s.id, s: s.subject, cx: s.x, cy: s.y, r: r + 30, title: s.title }
    })
  const agg = new Map<string, { a: RNode; b: RNode; count: number }>()
  for (const [x, y] of links) {
    if (x.subject === y.subject) continue
    const sa = nodes.find(n => n.depth === 1 && n.subject === Math.min(x.subject, y.subject))
    const sb = nodes.find(n => n.depth === 1 && n.subject === Math.max(x.subject, y.subject))
    if (!sa || !sb) continue
    const k = `${sa.id}|${sb.id}`
    const e = agg.get(k)
    if (e) e.count++
    else agg.set(k, { a: sa, b: sb, count: 1 })
  }
  return { lib, nodes, byId, subjects, treeEdges, links, subjectLinks: [...agg.values()] }
}

export function pathToRoot(m: Model, id: string): string[] {
  const out: string[] = []
  let c: RNode | undefined = m.byId.get(id)
  while (c) {
    out.push(c.id)
    c = c.parent ? m.byId.get(c.parent) : undefined
  }
  return out
}

// ---------------------------------------------------------------- semantic zoom
// k = screen px per world unit. Thresholds are expressed as on-screen spacing of each level
// (area ring ~155 u, topic spacing ~40 u), so they hold for any library size.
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
/** Star radius on screen: proportional to its world radius, clamped per level so far stars stay visible and near stars stay small. */
export function starPx(depth: number, k: number): number {
  const min = [5, 3.2, 1.8, 1.1, 0.8, 0.7][Math.min(depth, 5)]
  const max = [14, 16, 9, 6, 4.5, 4][Math.min(depth, 5)]
  return Math.max(min, Math.min(max, RAD[Math.min(depth, 5)] * k * 0.55))
}
export const zoomName = (k: number) => (k < 0.7 ? 'far' : k < 2.4 ? 'mid' : 'near')

// ---------------------------------------------------------------- label placement
export type Rect = { x: number; y: number; w: number; h: number }
/** Greedy, priority-ordered placement with a uniform grid for collision tests: a label is shown only where it fits. */
export class LabelGrid {
  private cells = new Map<number, Rect[]>()
  constructor(private cell = 96) {}
  private keys(r: Rect): number[] {
    const out: number[] = []
    const c = this.cell
    for (let gx = Math.floor(r.x / c); gx <= Math.floor((r.x + r.w) / c); gx++)
      for (let gy = Math.floor(r.y / c); gy <= Math.floor((r.y + r.h) / c); gy++) out.push(gx * 73856093 + gy * 19349663)
    return out
  }
  fits(r: Rect): boolean {
    for (const k of this.keys(r))
      for (const o of this.cells.get(k) ?? []) if (r.x < o.x + o.w && r.x + r.w > o.x && r.y < o.y + o.h && r.y + r.h > o.y) return false
    return true
  }
  add(r: Rect) {
    for (const k of this.keys(r)) {
      const a = this.cells.get(k)
      if (a) a.push(r)
      else this.cells.set(k, [r])
    }
  }
  tryAdd(rs: Rect[]): number {
    for (let i = 0; i < rs.length; i++)
      if (this.fits(rs[i])) {
        this.add(rs[i])
        return i
      }
    return -1
  }
}

const widthCache = new Map<string, number>()
export function textW(ctx: CanvasRenderingContext2D, font: string, text: string): number {
  const key = font + '\u0000' + text
  let w = widthCache.get(key)
  if (w === undefined) {
    ctx.font = font
    w = ctx.measureText(text).width
    widthCache.set(key, w)
  }
  return w
}

export type Placed = {
  n: RNode
  kind: 'subject' | 'area' | 'topic' | 'card' | 'concept'
  x: number
  y: number
  w: number
  h: number
  alpha: number
  font: string
  text: string
}

const STATE_RANK: Record<NodeState, number> = { in_progress: 3, learned: 2, ready: 1, not_ready: 0 }

/**
 * Decide which labels/cards to draw at this camera. Priority: forced (hover path, selection) > subjects > areas > topics
 * (in-progress/learned first) > concepts; within a tier, nodes nearer the screen centre first so the focus stays readable.
 */
export function placeLabels(
  ctx: CanvasRenderingContext2D,
  m: Model,
  toScreen: (n: RNode) => XY,
  W: number,
  H: number,
  z: Zoom,
  forced: Set<string>,
): Placed[] {
  const grid = new LabelGrid()
  const out: Placed[] = []
  const cx = W / 2
  const cy = H / 2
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
    else if (n.depth === 3) tier = z.topicLabel > 0.02 || f ? 60 + STATE_RANK[n.state] : -1
    else tier = z.conceptLabel > 0.02 || f ? 40 : -1
    if (tier < 0) continue
    if (f) tier += 100
    cands.push({ n, s, tier, d: Math.hypot(s.x - cx, s.y - cy) })
  }
  cands.sort((a, b) => b.tier - a.tier || a.d - b.d)
  // reserve the subject core stars so labels do not cover them
  for (const c of cands) if (c.n.depth === 1) grid.add({ x: c.s.x - 8, y: c.s.y - 8, w: 16, h: 16 })

  for (const c of cands) {
    const { n, s } = c
    const f = forced.has(n.id)
    const r = starPx(n.depth, z.k)
    if (n.depth === 1) {
      const size = Math.round(z.k < 0.35 ? 17 : z.k < 1.2 ? 20 : 22)
      const font = `600 ${size}px ${FONT_SERIF}`
      const w = textW(ctx, font, n.title)
      const h = size + 4
      const rs = [
        { x: s.x - w / 2, y: s.y + r + 6, w, h },
        { x: s.x - w / 2, y: s.y - r - 6 - h, w, h },
      ]
      const i = grid.tryAdd(rs)
      if (i >= 0) out.push({ n, kind: 'subject', ...rs[i], alpha: f ? 1 : z.subjectLabel, font, text: n.title })
      continue
    }
    const card = n.depth === 3 && z.card > 0.02
    if (card) {
      const font = `500 13px ${FONT_SERIF}`
      const tw = Math.min(Math.max(textW(ctx, font, n.title), textW(ctx, `500 10.5px ${FONT_SANS}`, STATE_LABEL[n.state])), 168)
      const w = tw + 40
      const h = 40
      const rs = [{ x: s.x - 14, y: s.y - h / 2, w, h }, { x: s.x - w + 14, y: s.y - h / 2, w, h }]
      const i = grid.tryAdd(rs.map(q => ({ x: q.x - 3, y: q.y - 3, w: q.w + 6, h: q.h + 6 })))
      if (i >= 0) out.push({ n, kind: 'card', ...rs[i], alpha: f ? 1 : z.card, font, text: n.title })
      else if (f || c.tier >= 60) {
        // no room for a card: fall back to a plain label
        const lf = `500 12px ${FONT_SANS}`
        const lw = textW(ctx, lf, n.title)
        const q = [{ x: s.x + r + 5, y: s.y - 8, w: lw, h: 16 }, { x: s.x - r - 5 - lw, y: s.y - 8, w: lw, h: 16 }]
        const j = grid.tryAdd(q)
        if (j >= 0) out.push({ n, kind: 'topic', ...q[j], alpha: f ? 1 : z.topicLabel, font: lf, text: n.title })
      }
      continue
    }
    const kind = n.depth === 2 ? 'area' : n.depth === 3 ? 'topic' : 'concept'
    const size = kind === 'area' ? 14 : kind === 'topic' ? 12 : 11
    const font = kind === 'area' ? `600 ${size}px ${FONT_SANS}` : `${kind === 'topic' ? 500 : 400} ${size}px ${FONT_SANS}`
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
      out.push({ n, kind, ...rs[i], alpha: a, font, text: n.title })
    }
  }
  return out
}

function ellipsize(ctx: CanvasRenderingContext2D, font: string, text: string, max: number): string {
  if (textW(ctx, font, text) <= max) return text
  let lo = 0
  let hi = text.length
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1
    if (textW(ctx, font, text.slice(0, mid) + '…') <= max) lo = mid
    else hi = mid - 1
  }
  return text.slice(0, lo) + '…'
}

export function drawGlyph(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, state: NodeState) {
  ctx.lineWidth = 1.4
  ctx.strokeStyle = STATE_COLOR[state]
  ctx.beginPath()
  ctx.arc(x, y, r, 0, Math.PI * 2)
  ctx.stroke()
  ctx.fillStyle = STATE_COLOR[state]
  if (state === 'learned') {
    ctx.beginPath()
    ctx.arc(x, y, r, 0, Math.PI * 2)
    ctx.fill()
  } else if (state === 'in_progress') {
    ctx.beginPath()
    ctx.arc(x, y, r, -Math.PI / 2, Math.PI / 2)
    ctx.closePath()
    ctx.fill()
  }
}

/** Draw labels and cards chosen by placeLabels. `hi` = ids on the hover/selection path (drawn in yellow). */
export function drawLabels(ctx: CanvasRenderingContext2D, placed: Placed[], hi: Set<string> | null, selected: string | null, dim: boolean) {
  ctx.textBaseline = 'middle'
  for (const p of placed) {
    const on = hi?.has(p.n.id) ?? false
    const a = p.alpha * (dim && !on ? 0.3 : 1)
    if (a <= 0.01) continue
    ctx.globalAlpha = a
    if (p.kind === 'card') {
      const sel = selected === p.n.id
      ctx.fillStyle = C.surface
      ctx.beginPath()
      ctx.roundRect(p.x, p.y, p.w, p.h, 8)
      ctx.fill()
      ctx.lineWidth = sel ? 1.5 : 1
      ctx.strokeStyle = sel || on ? C.yellow : mix(hue(p.n.subject), C.line, 0.55)
      ctx.stroke()
      drawGlyph(ctx, p.x + 15, p.y + 14, 5, p.n.state)
      ctx.font = p.font
      ctx.fillStyle = p.n.state === 'not_ready' ? C.text2 : C.text
      ctx.textAlign = 'left'
      ctx.fillText(ellipsize(ctx, p.font, p.text, p.w - 38), p.x + 27, p.y + 14.5)
      ctx.font = `500 10.5px ${FONT_SANS}`
      ctx.fillStyle = C.text3
      ctx.fillText(STATE_LABEL[p.n.state], p.x + 27, p.y + 29)
      continue
    }
    ctx.font = p.font
    ctx.textAlign = 'left'
    if (p.kind === 'subject') {
      ctx.fillStyle = on ? C.yellow : mix(hue(p.n.subject), C.text, 0.35)
      ctx.shadowColor = 'rgba(0,0,0,0.85)'
      ctx.shadowBlur = 8
      ctx.fillText(p.text, p.x, p.y + p.h / 2)
      ctx.shadowBlur = 0
    } else {
      ctx.fillStyle = on ? C.yellow : p.kind === 'area' ? mix(hue(p.n.subject), C.text, 0.6) : p.kind === 'topic' ? C.text : C.text2
      ctx.shadowColor = 'rgba(0,0,0,0.9)'
      ctx.shadowBlur = 4
      ctx.fillText(p.text, p.x, p.y + p.h / 2)
      ctx.shadowBlur = 0
    }
  }
  ctx.globalAlpha = 1
}

// ---------------------------------------------------------------- colors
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
export type Spawn = { from: Map<string, XY>; delay: Map<string, number>; t0: number; dur: number }
export const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3)
/** Position and appearance (0..1) of a node at time `now` while it spawns from its parent. */
export function spawnState(sp: Spawn | null, id: string, x: number, y: number, now: number): { x: number; y: number; a: number } {
  if (!sp) return { x, y, a: 1 }
  const f = sp.from.get(id)
  if (!f) return { x, y, a: 1 }
  const t = Math.max(0, Math.min(1, (now - sp.t0 - (sp.delay.get(id) ?? 0)) / sp.dur))
  const e = easeOutCubic(t)
  return { x: f.x + (x - f.x) * e, y: f.y + (y - f.y) * e, a: t }
}
export function spawnDone(sp: Spawn | null, now: number) {
  if (!sp) return true
  let maxDelay = 0
  for (const d of sp.delay.values()) maxDelay = Math.max(maxDelay, d)
  return now - sp.t0 > sp.dur + maxDelay + 50
}
