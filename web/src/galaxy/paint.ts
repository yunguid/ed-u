// Canvas2D painters: starfield, subject nebulae, star sprites, edges, highlights, the ghost and the pulses.
import type { XY } from './layout.ts'
import { BRIGHT, C, FONT_SANS, hexRgb, rgba, spawnState, starPx, textW, WHITE_CORE, type Model, type Rect, type RNode, type Spawn, type Zoom } from './scene.ts'

const spriteCache = new Map<string, HTMLCanvasElement>()
function sprite(key: string, size: number, draw: (g: CanvasRenderingContext2D, s: number) => void): HTMLCanvasElement {
  let c = spriteCache.get(key)
  if (!c) {
    c = document.createElement('canvas')
    c.width = c.height = size
    draw(c.getContext('2d')!, size)
    spriteCache.set(key, c)
  }
  return c
}

/** Star: a bright core (white once learned) fading into the subject colour. */
function starSprite(h: string, white: boolean): HTMLCanvasElement {
  return sprite(`star${h}${white}`, 128, (g, s) => {
    const [r, gg, b] = hexRgb(h)
    const grd = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2)
    grd.addColorStop(0, white ? 'rgba(255,255,255,1)' : `rgba(${Math.min(255, r + 60)},${Math.min(255, gg + 60)},${Math.min(255, b + 60)},1)`)
    grd.addColorStop(0.18, `rgba(${r},${gg},${b},1)`)
    grd.addColorStop(0.26, `rgba(${r},${gg},${b},${white ? 0.55 : 0.28})`)
    grd.addColorStop(0.55, `rgba(${r},${gg},${b},${white ? 0.16 : 0.05})`)
    grd.addColorStop(1, `rgba(${r},${gg},${b},0)`)
    g.fillStyle = grd
    g.fillRect(0, 0, s, s)
  })
}

function nebulaSprite(h: string): HTMLCanvasElement {
  return sprite(`neb${h}`, 256, (g, s) => {
    const [r, gg, b] = hexRgb(h)
    const grd = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2)
    grd.addColorStop(0, `rgba(${r},${gg},${b},0.16)`)
    grd.addColorStop(0.45, `rgba(${r},${gg},${b},0.07)`)
    grd.addColorStop(1, `rgba(${r},${gg},${b},0)`)
    g.fillStyle = grd
    g.fillRect(0, 0, s, s)
  })
}

/** A 1024 px tile of faint background stars (seeded, so it is the same on every load). */
function starTile(): HTMLCanvasElement {
  return sprite('field', 1024, g => {
    let seed = 3
    const r = () => {
      seed = (seed + 0x6d2b79f5) >>> 0
      let t = seed
      t = Math.imul(t ^ (t >>> 15), t | 1)
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296
    }
    for (let i = 0; i < 520; i++) {
      g.fillStyle = `rgba(235,219,178,${0.07 + r() * r() * 0.42})`
      const s = r() < 0.92 ? 1 : 1.6
      g.fillRect(r() * 1024, r() * 1024, s, s)
    }
  })
}

/** Background: chrome colour, a faint parallax starfield, and one nebula per subject. */
export function drawBackground(ctx: CanvasRenderingContext2D, W: number, H: number, m: Model, toScreen: (p: XY) => XY, z: Zoom, dim: boolean) {
  ctx.fillStyle = C.chrome
  ctx.fillRect(0, 0, W, H)
  const t = starTile()
  const o = toScreen({ x: 0, y: 0 })
  const ox = (((o.x * 0.06) % 1024) + 1024) % 1024
  const oy = (((o.y * 0.06) % 1024) + 1024) % 1024
  for (let x = ox - 1024; x < W; x += 1024) for (let y = oy - 1024; y < H; y += 1024) ctx.drawImage(t, x, y)
  ctx.globalCompositeOperation = 'lighter'
  ctx.globalAlpha = z.nebula * (dim ? 0.5 : 1)
  for (const s of m.subjects) {
    const p = toScreen({ x: s.cx, y: s.cy })
    const R = s.r * z.k * 1.35
    if (p.x + R < 0 || p.y + R < 0 || p.x - R > W || p.y - R > H) continue
    ctx.drawImage(nebulaSprite(s.color), p.x - R, p.y - R, R * 2, R * 2)
  }
  ctx.globalAlpha = 1
  ctx.globalCompositeOperation = 'source-over'
}

/** Hover: the path to the core, the nodes the focus links to, and the focus itself. */
export type Highlight = { path: Set<number>; linked: Set<number>; focus: number } | null
/** A placement's proposed spot in world units: `from` the anchor (dashed edge), `to` an umbrella's adopted subjects. */
export type GhostSpot = { x: number; y: number; from: XY | null; to: XY[]; title: string }
/** Nodes to pulse (focus with pulse), from t0 (ms, performance.now) for PULSE_MS. */
export type Pulse = { ids: number[]; t0: number }
export const PULSE_MS = 1800

const inView = (p: XY, W: number, H: number, pad = 40) => p.x > -pad && p.y > -pad && p.x < W + pad && p.y < H + pad

/** Tree edges, links, stars, rings and the ghost. Returns each node's screen position and spawn appearance. */
export function drawGraph(
  ctx: CanvasRenderingContext2D,
  W: number,
  H: number,
  m: Model,
  toScreen: (p: XY) => XY,
  z: Zoom,
  hl: Highlight,
  selected: number | null,
  sp: Spawn | null,
  now: number,
): Map<number, { x: number; y: number; a: number }> {
  const pos = new Map<number, { x: number; y: number; a: number }>()
  for (const n of m.nodes) {
    const st = spawnState(sp, n.id, n.x, n.y, now)
    const s = toScreen(st)
    pos.set(n.id, { x: s.x, y: s.y, a: st.a })
  }
  const dim = hl !== null

  // tree edges, one path per subject colour; spokes from the core dashed
  const bySubject = new Map<string, [RNode, RNode][]>()
  for (const e of m.treeEdges) {
    if (e[0].depth === 0) continue
    const arr = bySubject.get(e[1].color)
    if (arr) arr.push(e)
    else bySubject.set(e[1].color, [e])
  }
  ctx.lineWidth = 1
  ctx.globalAlpha = dim ? 0.35 : 1
  for (const [color, es] of bySubject) {
    ctx.strokeStyle = rgba(color, 0.26)
    ctx.beginPath()
    for (const [a, b] of es) {
      const pa = pos.get(a.id)!
      const pb = pos.get(b.id)!
      if (!inView(pa, W, H, 400) && !inView(pb, W, H, 400)) continue
      ctx.moveTo(pa.x, pa.y)
      ctx.lineTo(pb.x, pb.y)
    }
    ctx.stroke()
  }
  ctx.globalAlpha = dim ? 0.3 : 1
  ctx.setLineDash([2, 6])
  ctx.strokeStyle = rgba(C.text, 0.1)
  ctx.beginPath()
  for (const [a, b] of m.treeEdges)
    if (a.depth === 0) {
      const pa = pos.get(a.id)!
      const pb = pos.get(b.id)!
      ctx.moveTo(pa.x, pa.y)
      ctx.lineTo(pb.x, pb.y)
    }
  ctx.stroke()
  ctx.setLineDash([])

  // links: faint quadratic arcs, bowed to one side so parallel links separate
  const arc = (pa: XY, pb: XY) => {
    const mx = (pa.x + pb.x) / 2
    const my = (pa.y + pb.y) / 2
    const dx = pb.x - pa.x
    const dy = pb.y - pa.y
    ctx.moveTo(pa.x, pa.y)
    ctx.quadraticCurveTo(mx - dy * 0.2, my + dx * 0.2, pb.x, pb.y)
  }
  // Far: one arc per subject pair, width by count. Closer: individual links with both ends on screen, and a short
  // fading stub toward the other end when only one end is (links that merely cross the view are noise).
  const agg = 1 - z.links
  if (agg > 0.01) {
    ctx.globalAlpha = agg * (dim ? 0.3 : 1)
    ctx.strokeStyle = rgba(C.text, 0.13)
    for (const l of m.subjectLinks) {
      ctx.lineWidth = Math.min(5, 0.8 + Math.log2(l.count) * 0.9)
      ctx.beginPath()
      arc(pos.get(l.a.id)!, pos.get(l.b.id)!)
      ctx.stroke()
    }
  }
  if (z.links > 0.01) {
    ctx.lineWidth = 1
    ctx.globalAlpha = z.links * (dim ? 0.25 : 1)
    ctx.strokeStyle = rgba(C.text, 0.14)
    ctx.beginPath()
    const stubs: [XY, XY][] = []
    for (const [a, b] of m.links) {
      const pa = pos.get(a.id)!
      const pb = pos.get(b.id)!
      const va = inView(pa, W, H, 0)
      const vb = inView(pb, W, H, 0)
      if (va && vb) arc(pa, pb)
      else if (va) stubs.push([pa, pb])
      else if (vb) stubs.push([pb, pa])
    }
    ctx.stroke()
    for (const [p, q] of stubs) {
      const dx = q.x - p.x
      const dy = q.y - p.y
      const L = Math.hypot(dx, dy) || 1
      const len = Math.min(56, L)
      const ex = p.x + (dx / L) * len
      const ey = p.y + (dy / L) * len
      const g = ctx.createLinearGradient(p.x, p.y, ex, ey)
      g.addColorStop(0, rgba(C.text, 0.32))
      g.addColorStop(1, rgba(C.text, 0))
      ctx.strokeStyle = g
      ctx.beginPath()
      ctx.moveTo(p.x, p.y)
      ctx.lineTo(ex, ey)
      ctx.stroke()
    }
  }
  ctx.globalAlpha = 1

  // hover: the path to the core in brass, the focus node's own links in text colour
  if (hl) {
    ctx.lineWidth = 2
    ctx.strokeStyle = C.brass
    ctx.beginPath()
    for (const id of hl.path) {
      const n = m.byId.get(id)!
      if (n.parent === null || !hl.path.has(n.parent)) continue
      const pa = pos.get(n.parent)!
      const pb = pos.get(id)!
      ctx.moveTo(pa.x, pa.y)
      ctx.lineTo(pb.x, pb.y)
    }
    ctx.stroke()
    ctx.lineWidth = 1.5
    ctx.strokeStyle = rgba(C.text, 0.75)
    ctx.beginPath()
    for (const [a, b] of m.links) if (a.id === hl.focus || b.id === hl.focus) arc(pos.get(a.id)!, pos.get(b.id)!)
    ctx.stroke()
  }

  // stars (additive glow). Subjects, areas and the core are anchors and always bright; topics and deeper shine by stage.
  ctx.globalCompositeOperation = 'lighter'
  for (const n of m.nodes) {
    const p = pos.get(n.id)!
    if (!inView(p, W, H)) continue
    const r = starPx(n.depth, z.k) * (0.4 + 0.6 * p.a)
    const anchor = n.depth <= 2
    const on = !hl || hl.path.has(n.id) || hl.linked.has(n.id)
    ctx.globalAlpha = (anchor ? 1 : BRIGHT[n.stage]) * p.a * (on ? 1 : 0.22)
    const S = r * (!anchor && n.stage === 'mastered' ? 5.2 : anchor ? 4.6 : 3.4)
    ctx.drawImage(starSprite(n.color, n.depth <= 1 || (!anchor && WHITE_CORE[n.stage])), p.x - S / 2, p.y - S / 2, S, S)
  }
  ctx.globalCompositeOperation = 'source-over'
  ctx.globalAlpha = 1

  if (selected !== null && pos.has(selected)) {
    const n = m.byId.get(selected)!
    const p = pos.get(selected)!
    ctx.lineWidth = 2
    ctx.strokeStyle = C.brass
    ctx.beginPath()
    ctx.arc(p.x, p.y, starPx(n.depth, z.k) + 5, 0, Math.PI * 2)
    ctx.stroke()
  }
  // spawn flash: an expanding brass ring on each new node as it arrives
  if (sp) {
    ctx.lineWidth = 1.5
    for (const id of sp.from.keys()) {
      const p = pos.get(id)
      if (!p || sp.moved.has(id) || p.a <= 0 || p.a >= 1) continue
      ctx.strokeStyle = rgba(C.brass, (1 - p.a) * 0.8)
      ctx.beginPath()
      ctx.arc(p.x, p.y, 4 + p.a * 18, 0, Math.PI * 2)
      ctx.stroke()
    }
  }
  return pos
}

/** Two expanding brass rings on each pulsed node. */
export function drawPulse(ctx: CanvasRenderingContext2D, m: Model, pos: Map<number, XY>, z: Zoom, pulse: Pulse, now: number) {
  const t = (now - pulse.t0) / PULSE_MS
  if (t < 0 || t >= 1) return
  const f = (t * 2) % 1
  ctx.lineWidth = 2
  ctx.strokeStyle = rgba(C.brass, (1 - f) * 0.9)
  ctx.beginPath()
  for (const id of pulse.ids) {
    const n = m.byId.get(id)
    const p = pos.get(id)
    if (!n || !p) continue
    const r = starPx(n.depth, z.k) + 4 + f * 26
    ctx.moveTo(p.x + r, p.y)
    ctx.arc(p.x, p.y, r, 0, Math.PI * 2)
  }
  ctx.stroke()
}

const GHOST_FONT = `italic 500 15px ${FONT_SANS}`
const ghostRadius = (z: Zoom) => Math.max(6, starPx(2, z.k) + 3)

/** Screen box of the ghost star and its title, which other labels keep clear of. */
export function ghostBox(ctx: CanvasRenderingContext2D, g: GhostSpot, toScreen: (p: XY) => XY, z: Zoom): Rect {
  const p = toScreen(g)
  const r = ghostRadius(z)
  const h = Math.max(r, 10)
  return { x: p.x - r, y: p.y - h, w: 2 * r + 8 + textW(ctx, GHOST_FONT, g.title), h: 2 * h }
}

/**
 * How long the ghost breathes after it appears: 2.5 breaths of 2.6 s, ending bright. Then it holds still, so a ghost
 * waiting for the learner's choice costs no redraws.
 */
export const GHOST_BREATHE_MS = 5 * Math.PI * 420

/**
 * The ghost star: an outline star at the proposed spot that breathes for GHOST_BREATHE_MS after it appears (`since`, ms),
 * dashed edges from the anchor and to adopted subjects, and its title.
 */
export function drawGhost(ctx: CanvasRenderingContext2D, g: GhostSpot, toScreen: (p: XY) => XY, z: Zoom, since: number) {
  const p = toScreen(g)
  const breathe = since < GHOST_BREATHE_MS ? 0.5 - 0.5 * Math.cos(since / 420) : 1
  ctx.setLineDash([4, 5])
  ctx.lineWidth = 1.2
  ctx.strokeStyle = rgba(C.text, 0.55)
  ctx.beginPath()
  for (const q of [...(g.from ? [g.from] : []), ...g.to]) {
    const s = toScreen(q)
    ctx.moveTo(s.x, s.y)
    ctx.lineTo(p.x, p.y)
  }
  ctx.stroke()
  const r = ghostRadius(z)
  ctx.strokeStyle = rgba(C.text, 0.5 + 0.35 * breathe)
  ctx.beginPath()
  ctx.arc(p.x, p.y, r, 0, Math.PI * 2)
  ctx.stroke()
  ctx.setLineDash([])
  ctx.globalCompositeOperation = 'lighter'
  ctx.globalAlpha = 0.35 + 0.3 * breathe
  const S = r * 3.4
  ctx.drawImage(starSprite(C.text, true), p.x - S / 2, p.y - S / 2, S, S)
  ctx.globalCompositeOperation = 'source-over'
  ctx.globalAlpha = 1
  ctx.font = GHOST_FONT
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'left'
  ctx.fillStyle = C.text
  ctx.shadowColor = 'rgba(0,0,0,0.9)'
  ctx.shadowBlur = 6
  ctx.fillText(g.title, p.x + r + 8, p.y)
  ctx.shadowBlur = 0
}
