// Canvas2D painters: starfield, subject nebulae, star sprites, edges. Used by the canvas renderer;
// the sigma renderer reuses the background (starfield + nebulae + learned halos) under its WebGL layer.
import { rng } from './data.ts'
import { BRIGHT, C, hexRgb, hue, rgba, spawnState, starPx, type Model, type RNode, type Spawn, type Zoom } from './scene.ts'
import type { XY } from './layout.ts'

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

/** Star: bright core fading into the subject hue. The halo ring is 4x the core radius. */
export function starSprite(h: string, learned: boolean): HTMLCanvasElement {
  return sprite(`star${h}${learned}`, 128, (g, s) => {
    const [r, gg, b] = hexRgb(h)
    const grd = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2)
    grd.addColorStop(0, learned ? 'rgba(255,255,255,1)' : `rgba(${Math.min(255, r + 60)},${Math.min(255, gg + 60)},${Math.min(255, b + 60)},1)`)
    grd.addColorStop(0.18, `rgba(${r},${gg},${b},1)`)
    grd.addColorStop(0.26, `rgba(${r},${gg},${b},${learned ? 0.55 : 0.28})`)
    grd.addColorStop(0.55, `rgba(${r},${gg},${b},${learned ? 0.16 : 0.05})`)
    grd.addColorStop(1, `rgba(${r},${gg},${b},0)`)
    g.fillStyle = grd
    g.fillRect(0, 0, s, s)
  })
}

export function nebulaSprite(h: string): HTMLCanvasElement {
  return sprite(`neb${h}`, 256, (g, s) => {
    const [r, gg, b] = hexRgb(h)
    const grd = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2)
    grd.addColorStop(0, `rgba(${r},${gg},${b},0.20)`)
    grd.addColorStop(0.45, `rgba(${r},${gg},${b},0.085)`)
    grd.addColorStop(1, `rgba(${r},${gg},${b},0)`)
    g.fillStyle = grd
    g.fillRect(0, 0, s, s)
  })
}

let starTile: HTMLCanvasElement | null = null
function tile(): HTMLCanvasElement {
  if (starTile) return starTile
  const c = document.createElement('canvas')
  c.width = c.height = 1024
  const g = c.getContext('2d')!
  const r = rng(3)
  for (let i = 0; i < 520; i++) {
    const a = 0.08 + r() * r() * 0.5
    g.fillStyle = `rgba(236,231,226,${a})`
    const s = r() < 0.92 ? 1 : 1.6
    g.fillRect(r() * 1024, r() * 1024, s, s)
  }
  return (starTile = c)
}

/** Background: chrome colour, a faint parallax starfield, and one nebula per subject. */
export function drawBackground(ctx: CanvasRenderingContext2D, W: number, H: number, m: Model, toScreen: (p: XY) => XY, z: Zoom, dim: boolean) {
  ctx.fillStyle = C.chrome
  ctx.fillRect(0, 0, W, H)
  const t = tile()
  const o = toScreen({ x: 0, y: 0 })
  const ox = (((o.x * 0.06) % 1024) + 1024) % 1024
  const oy = (((o.y * 0.06) % 1024) + 1024) % 1024
  for (let x = ox - 1024; x < W; x += 1024) for (let y = oy - 1024; y < H; y += 1024) ctx.drawImage(t, x, y)
  ctx.globalCompositeOperation = 'lighter'
  for (const s of m.subjects) {
    const p = toScreen({ x: s.cx, y: s.cy })
    const R = s.r * z.k * 1.35
    if (p.x + R < 0 || p.y + R < 0 || p.x - R > W || p.y - R > H) continue
    ctx.globalAlpha = z.nebula * (dim ? 0.5 : 1)
    ctx.drawImage(nebulaSprite(hue(s.s)), p.x - R, p.y - R, R * 2, R * 2)
  }
  ctx.globalAlpha = 1
  ctx.globalCompositeOperation = 'source-over'
}

export type Highlight = { path: Set<string>; linked: Set<string>; focus: string } | null

/** Tree edges, cross-link arcs and stars on Canvas2D. Edges are batched into one path per style. */
export function drawGraph(
  ctx: CanvasRenderingContext2D,
  W: number,
  H: number,
  m: Model,
  toScreen: (p: XY) => XY,
  z: Zoom,
  hl: Highlight,
  selected: string | null,
  sp: Spawn | null,
  now: number,
) {
  const pos = new Map<string, { x: number; y: number; a: number }>()
  for (const n of m.nodes) {
    const st = spawnState(sp, n.id, n.x, n.y, now)
    const s = toScreen(st)
    pos.set(n.id, { x: s.x, y: s.y, a: st.a })
  }
  const vis = (p: { x: number; y: number }, pad = 40) => p.x > -pad && p.y > -pad && p.x < W + pad && p.y < H + pad
  const dim = hl !== null

  // tree edges, one path per subject hue
  const bySubject = new Map<number, [RNode, RNode][]>()
  for (const e of m.treeEdges) {
    const s = e[1].subject
    const arr = bySubject.get(s)
    if (arr) arr.push(e)
    else bySubject.set(s, [e])
  }
  ctx.lineWidth = 1
  for (const [s, es] of bySubject) {
    ctx.strokeStyle = rgba(hue(s), s < 0 ? 0.07 : 0.26)
    ctx.globalAlpha = dim ? 0.35 : 1
    ctx.beginPath()
    for (const [a, b] of es) {
      const pa = pos.get(a.id)!
      const pb = pos.get(b.id)!
      if (!vis(pa, 400) && !vis(pb, 400)) continue
      if (a.depth === 0) {
        // library core -> subject: a faint dashed spoke
        continue
      }
      ctx.moveTo(pa.x, pa.y)
      ctx.lineTo(pb.x, pb.y)
    }
    ctx.stroke()
  }
  // spokes from the library core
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

  // cross-links: faint arcs (quadratic, bowed to one side so parallel links separate)
  const arc = (pa: XY, pb: XY) => {
    const mx = (pa.x + pb.x) / 2
    const my = (pa.y + pb.y) / 2
    const dx = pb.x - pa.x
    const dy = pb.y - pa.y
    ctx.moveTo(pa.x, pa.y)
    ctx.quadraticCurveTo(mx - dy * 0.2, my + dx * 0.2, pb.x, pb.y)
  }
  // Semantic zoom for links. Far: one arc per subject pair, width by count. Closer: individual links, but only those with
  // an endpoint on screen (links that merely cross the view are noise), and links much longer than the screen fade out.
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
    // both ends on screen: a faint arc. One end on screen: a short fading stub toward the other end.
    ctx.lineWidth = 1
    ctx.globalAlpha = z.links * (dim ? 0.25 : 1)
    ctx.strokeStyle = rgba(C.text, 0.14)
    ctx.beginPath()
    const stubs: [XY, XY][] = []
    for (const [a, b] of m.links) {
      const pa = pos.get(a.id)!
      const pb = pos.get(b.id)!
      const va = vis(pa, 0)
      const vb = vis(pb, 0)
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

  // highlight: path to root in yellow, the focus node's own links in text colour
  if (hl) {
    ctx.lineWidth = 2
    ctx.strokeStyle = C.yellow
    ctx.beginPath()
    for (const id of hl.path) {
      const n = m.byId.get(id)!
      if (!n.parent || !hl.path.has(n.parent)) continue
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

  // stars (additive glow)
  ctx.globalCompositeOperation = 'lighter'
  for (const n of m.nodes) {
    const p = pos.get(n.id)!
    if (!vis(p)) continue
    const r = starPx(n.depth, z.k) * (0.4 + 0.6 * p.a)
    const learned = n.depth >= 3 && n.state === 'learned'
    const b = n.depth <= 2 ? 1 : BRIGHT[n.state]
    const on = !hl || hl.path.has(n.id) || hl.linked.has(n.id)
    ctx.globalAlpha = b * p.a * (on ? 1 : 0.22)
    const S = r * (learned ? 5.2 : n.depth <= 2 ? 4.6 : 3.4)
    ctx.drawImage(starSprite(n.depth === 0 ? C.text : hue(n.subject), learned || n.depth <= 1), p.x - S / 2, p.y - S / 2, S, S)
  }
  ctx.globalCompositeOperation = 'source-over'
  ctx.globalAlpha = 1

  // rings: selection (yellow) and "ready" nodes (thin blue ring) when close enough to read
  if (z.k > 1.2) {
    ctx.lineWidth = 1
    ctx.strokeStyle = rgba(C.blue, 0.55)
    ctx.beginPath()
    for (const n of m.nodes) {
      if (n.state !== 'ready' || n.depth < 3) continue
      const p = pos.get(n.id)!
      if (!vis(p)) continue
      const r = starPx(n.depth, z.k) + 2.5
      ctx.moveTo(p.x + r, p.y)
      ctx.arc(p.x, p.y, r, 0, Math.PI * 2)
    }
    ctx.stroke()
  }
  if (selected && pos.has(selected)) {
    const n = m.byId.get(selected)!
    const p = pos.get(selected)!
    ctx.lineWidth = 2
    ctx.strokeStyle = C.yellow
    ctx.beginPath()
    ctx.arc(p.x, p.y, starPx(n.depth, z.k) + 5, 0, Math.PI * 2)
    ctx.stroke()
  }
  // spawn flash: an expanding ring on each new node as it arrives
  if (sp) {
    ctx.lineWidth = 1.5
    for (const id of sp.from.keys()) {
      const p = pos.get(id)
      if (!p || p.a <= 0 || p.a >= 1) continue
      ctx.strokeStyle = rgba(C.yellow, (1 - p.a) * 0.8)
      ctx.beginPath()
      ctx.arc(p.x, p.y, 4 + p.a * 18, 0, Math.PI * 2)
      ctx.stroke()
    }
  }
  return pos
}
