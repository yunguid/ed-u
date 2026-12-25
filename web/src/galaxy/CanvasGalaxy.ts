// The galaxy renderer: one Canvas2D with sprites and batched paths, pan/zoom camera, hit-testing through a d3-quadtree.
// Imperative; GalaxyView mounts it and feeds it models, selection, ghost and focus.
import { quadtree, type Quadtree } from 'd3-quadtree'
import type { XY } from './layout.ts'
import { drawBackground, drawGhost, drawGraph, drawPulse, ghostBox, GHOST_BREATHE_MS, PULSE_MS, type GhostSpot, type Highlight, type Pulse } from './paint.ts'
import { C, clearTextWidths, drawLabels, FONT_SANS, pathToCore, placeLabels, spawnDone, starPx, zoomLevels, type Label, type Model, type Rect, type RNode, type Spawn } from './scene.ts'

/** Camera: world point (cx, cy) at the canvas centre, k screen px per world unit. */
export type View = { cx: number; cy: number; k: number }
export const MIN_K = 0.08
export const MAX_K = 7

export type GalaxyEvents = {
  /** A click on a star (its id) or on empty space (null). */
  onSelect(id: number | null): void
  /** The labelled nodes, in label priority order, reported at most every LABEL_REPORT_MS while they change. */
  onLabels(ids: number[]): void
}
const LABEL_REPORT_MS = 300
/** Time constant of a keyboard nudge's ease toward its target (ms). */
const GLIDE_MS = 80

/** Camera tween in log-zoom space (feels uniform when zooming across levels), ease in-out cubic. */
function tweenView(a: View, b: View, t: number): View {
  const e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2
  const lk = Math.log(a.k) + (Math.log(b.k) - Math.log(a.k)) * e
  return { cx: a.cx + (b.cx - a.cx) * e, cy: a.cy + (b.cy - a.cy) * e, k: Math.exp(lk) }
}

/** Clamp visible canvas dimensions so narrow or short viewports never invert pan or produce negative scale. */
export function clampViewport(W: number, H: number, rightPad: number): { availW: number; availH: number } {
  return { availW: Math.max(120, W - rightPad), availH: Math.max(120, H) }
}

/** Normalize WheelEvent deltaY across pixel (0), line (1), and page (2) delta modes. */
export function normalizeWheelDelta(deltaY: number, deltaMode: number, pageHeight: number): number {
  if (deltaMode === 1) return deltaY * 16
  if (deltaMode === 2) return deltaY * pageHeight
  return deltaY
}

/** Hit-test visible rendered topic cards or labels at canvas coordinates (sx, sy). */
export function pickLabelHit(labels: readonly Label[], sx: number, sy: number, kind?: 'card' | 'label'): number | null {
  for (let i = labels.length - 1; i >= 0; i--) {
    const l = labels[i]
    if (l.alpha <= 0.01) continue
    if (kind === 'card' && l.kind !== 'card') continue
    if (kind === 'label' && l.kind === 'card') continue
    if (sx >= l.x && sx <= l.x + l.w && sy >= l.y && sy <= l.y + l.h) return l.n.id
  }
  return null
}

/** Camera framing `points` within the visible canvas area (minus `rightPad`), zoomed no closer than `maxK`. */
export function computeViewFor(points: readonly XY[], W: number, H: number, rightPad: number, maxK: number): View {
  if (!points.length) return { cx: 0, cy: 0, k: 0.5 }
  let x0 = Infinity
  let y0 = Infinity
  let x1 = -Infinity
  let y1 = -Infinity
  for (const p of points) {
    x0 = Math.min(x0, p.x)
    y0 = Math.min(y0, p.y)
    x1 = Math.max(x1, p.x)
    y1 = Math.max(y1, p.y)
  }
  const { availW, availH } = clampViewport(W, H, rightPad)
  const padX = Math.min(70, availW * 0.25)
  const padY = Math.min(70, availH * 0.25)
  const fit = Math.min((availW - padX * 2) / Math.max(1, x1 - x0), (availH - padY * 2) / Math.max(1, y1 - y0))
  const k = Math.max(MIN_K, Math.min(maxK, fit))
  return { cx: (x0 + x1) / 2 + (W - availW) / 2 / k, cy: (y0 + y1) / 2, k }
}

export class CanvasGalaxy {
  private host: HTMLElement
  private ev: GalaxyEvents
  /** DOM elements drawn over the canvas (the legend), and their boxes in canvas px: labels keep clear of them. */
  private covers: HTMLElement[]
  private coverRects: Rect[] = []
  private canvas: HTMLCanvasElement
  private ctx: CanvasRenderingContext2D
  private m: Model | null = null
  private qt: Quadtree<RNode> | null = null
  private spawn: Spawn | null = null
  private ghost: GhostSpot | null = null
  /** When the ghost last appeared or moved (performance.now), for its breathing. */
  private ghostAt = 0
  private pulse: Pulse | null = null
  private view: View = { cx: 0, cy: 0, k: 0.5 }
  private anim: { from: View; to: View; t0: number; ms: number } | null = null
  /** Keyboard nudges: the camera eases toward `to` each frame, so a held key (repeated retargets) moves smoothly. */
  private glide: { to: View; at: number } | null = null
  private selected: number | null = null
  private hover: number | null = null
  private rightPad = 0
  private raf = 0
  private W = 0
  private H = 0
  private dpr = 1
  private rect = { left: 0, top: 0, width: 0, height: 0 }
  private ro: ResizeObserver
  private onScroll: () => void
  private reducedMotionQuery: MediaQueryList | null
  private labels: Label[] = []
  private labelled: number[] = []
  private labelTimer = 0
  private reported = ''
  /** JS time spent in each frame's draw (ms), for the benchmark. */
  frameMs: number[] = []

  constructor(host: HTMLElement, ev: GalaxyEvents, covers: HTMLElement[]) {
    this.host = host
    this.ev = ev
    this.covers = covers
    this.canvas = document.createElement('canvas')
    this.canvas.className = 'galaxy__canvas'
    this.canvas.setAttribute('aria-hidden', 'true')
    host.appendChild(this.canvas)
    this.ctx = this.canvas.getContext('2d')!
    this.reducedMotionQuery =
      typeof window !== 'undefined' && typeof window.matchMedia === 'function'
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : null
    this.onScroll = () => {
      const r = this.canvas.getBoundingClientRect()
      this.rect = { left: r.left, top: r.top, width: r.width, height: r.height }
    }
    window.addEventListener('scroll', this.onScroll, { passive: true, capture: true })
    window.addEventListener('resize', this.onScroll, { passive: true })
    this.ro = new ResizeObserver(() => this.resize())
    this.ro.observe(host)
    for (const el of covers) this.ro.observe(el)
    this.resize()
    this.bind()
    // Canvas text does not wait for web fonts: measure again once they are in.
    Promise.all([
      document.fonts.load(`italic 500 15px ${FONT_SANS}`),
      document.fonts.load(`500 12px ${FONT_SANS}`),
    ]).then(
      () => {
        clearTextWidths()
        this.invalidate()
      },
      e => console.error('ed-u: galaxy fonts did not load; labels use the fallback fonts', e),
    )
  }

  private reducedMotion(): boolean {
    return this.reducedMotionQuery?.matches ?? false
  }

  private resize() {
    const r = this.host.getBoundingClientRect()
    this.rect = { left: r.left, top: r.top, width: r.width, height: r.height }
    this.dpr = window.devicePixelRatio || 1
    this.W = r.width
    this.H = r.height
    this.canvas.width = Math.round(r.width * this.dpr)
    this.canvas.height = Math.round(r.height * this.dpr)
    this.coverRects = this.covers.map(el => {
      const c = el.getBoundingClientRect()
      return { x: c.left - r.left, y: c.top - r.top, w: c.width, h: c.height }
    })
    this.invalidate()
  }

  private toScreen = (p: XY): XY => ({ x: (p.x - this.view.cx) * this.view.k + this.W / 2, y: (p.y - this.view.cy) * this.view.k + this.H / 2 })
  private toWorld = (x: number, y: number): XY => ({ x: (x - this.W / 2) / this.view.k + this.view.cx, y: (y - this.H / 2) / this.view.k + this.view.cy })

  private pick(sx: number, sy: number): number | null {
    const cardHit = pickLabelHit(this.labels, sx, sy, 'card')
    if (cardHit !== null) return cardHit
    if (this.qt) {
      const w = this.toWorld(sx, sy)
      const hit = this.qt.find(w.x, w.y, 44 / this.view.k)
      if (hit) {
        const s = this.toScreen(hit)
        if (Math.hypot(s.x - sx, s.y - sy) <= starPx(hit.depth, this.view.k) + 8) return hit.id
      }
    }
    return pickLabelHit(this.labels, sx, sy, 'label')
  }

  private bind() {
    const c = this.canvas
    const pointers = new Map<number, { x: number; y: number }>()
    let drag: { pointerId: number; x: number; y: number; cx: number; cy: number; moved: boolean } | null = null
    let pinch: { startDist: number; startK: number; anchorWorld: XY } | null = null

    const startPinch = () => {
      const [p1, p2] = [...pointers.values()]
      const startDist = Math.max(1, Math.hypot(p2.x - p1.x, p2.y - p1.y))
      const midX = (p1.x + p2.x) / 2 - this.rect.left
      const midY = (p1.y + p2.y) / 2 - this.rect.top
      pinch = { startDist, startK: this.view.k, anchorWorld: this.toWorld(midX, midY) }
      drag = null
    }

    c.addEventListener('pointerdown', e => {
      if (e.button !== 0 && e.pointerType === 'mouse') return
      c.setPointerCapture(e.pointerId)
      this.anim = null
      this.glide = null
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
      if (pointers.size === 1) {
        drag = { pointerId: e.pointerId, x: e.clientX, y: e.clientY, cx: this.view.cx, cy: this.view.cy, moved: false }
        pinch = null
        c.style.cursor = 'grabbing'
      } else if (pointers.size === 2) {
        startPinch()
        c.style.cursor = 'grabbing'
      }
    })
    c.addEventListener('pointermove', e => {
      if (pointers.has(e.pointerId)) {
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
      }
      if (pinch && pointers.size >= 2) {
        const [p1, p2] = [...pointers.values()]
        const dist = Math.max(1, Math.hypot(p2.x - p1.x, p2.y - p1.y))
        const midX = (p1.x + p2.x) / 2 - this.rect.left
        const midY = (p1.y + p2.y) / 2 - this.rect.top
        const k = Math.max(MIN_K, Math.min(MAX_K, pinch.startK * (dist / pinch.startDist)))
        this.view = {
          k,
          cx: pinch.anchorWorld.x - (midX - this.W / 2) / k,
          cy: pinch.anchorWorld.y - (midY - this.H / 2) / k,
        }
        this.invalidate()
        return
      }
      if (drag && drag.pointerId === e.pointerId) {
        const dx = e.clientX - drag.x
        const dy = e.clientY - drag.y
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true
        this.view = { ...this.view, cx: drag.cx - dx / this.view.k, cy: drag.cy - dy / this.view.k }
        this.invalidate()
        return
      }
      if (pointers.size > 0) return
      const id = this.pick(e.clientX - this.rect.left, e.clientY - this.rect.top)
      if (id !== this.hover) {
        this.hover = id
        c.style.cursor = id !== null ? 'pointer' : 'grab'
        this.invalidate()
      }
    })
    const releasePointer = (e: PointerEvent, cancelled: boolean) => {
      const wasTap = !cancelled && drag !== null && drag.pointerId === e.pointerId && !drag.moved && pointers.size === 1
      pointers.delete(e.pointerId)
      if (wasTap) {
        drag = null
        pinch = null
        this.ev.onSelect(this.pick(e.clientX - this.rect.left, e.clientY - this.rect.top))
      } else if (pointers.size >= 2) {
        startPinch()
      } else if (pointers.size === 1) {
        pinch = null
        const [[remId, rem]] = [...pointers.entries()]
        drag = { pointerId: remId, x: rem.x, y: rem.y, cx: this.view.cx, cy: this.view.cy, moved: true }
      } else {
        drag = null
        pinch = null
      }
      if (!drag && !pinch) c.style.cursor = this.hover !== null ? 'pointer' : 'grab'
    }
    c.addEventListener('pointerup', e => releasePointer(e, false))
    c.addEventListener('pointercancel', e => releasePointer(e, true))
    c.addEventListener('pointerleave', () => {
      if (this.hover !== null && pointers.size === 0) {
        this.hover = null
        this.invalidate()
      }
    })
    c.addEventListener(
      'wheel',
      e => {
        e.preventDefault()
        this.anim = null
        this.glide = null
        const sx = e.clientX - this.rect.left
        const sy = e.clientY - this.rect.top
        const before = this.toWorld(sx, sy)
        const dy = normalizeWheelDelta(e.deltaY, e.deltaMode, this.H)
        const f = Math.exp(-dy * (e.ctrlKey ? 0.01 : 0.0018))
        const k = Math.max(MIN_K, Math.min(MAX_K, this.view.k * f))
        this.view = { k, cx: before.x - (sx - this.W / 2) / k, cy: before.y - (sy - this.H / 2) / k }
        this.invalidate()
      },
      { passive: false },
    )
  }

  /** A new model keeps the camera; the first one is framed whole. */
  setModel(m: Model) {
    const first = this.m === null
    this.m = m
    this.qt = quadtree<RNode>()
      .x(d => d.x)
      .y(d => d.y)
      .addAll(m.nodes.filter(n => n.depth > 0))
    if (first) this.view = this.viewFor(m.nodes, 2.2)
    this.invalidate()
  }
  startSpawn(sp: Spawn) {
    this.spawn = this.reducedMotion() ? null : sp
    this.invalidate()
  }
  setSelected(id: number | null) {
    this.selected = id
    this.invalidate()
  }
  setHover(id: number | null) {
    this.hover = id
    this.invalidate()
  }
  setGhost(g: GhostSpot | null) {
    if (g && (g.x !== this.ghost?.x || g.y !== this.ghost?.y || g.title !== this.ghost?.title)) this.ghostAt = performance.now()
    this.ghost = g
    this.invalidate()
  }
  /** Pulse the nodes, starting after `delayMs` (so a camera flight can land first). */
  pulseNodes(ids: number[], delayMs: number) {
    if (this.reducedMotion()) return
    this.pulse = { ids, t0: performance.now() + delayMs }
    this.invalidate()
  }
  /** Width of the panel over the canvas's right edge: framing and labels keep clear of it. */
  setRightPad(px: number) {
    this.rightPad = px
    this.invalidate()
  }
  getView(): View {
    return { ...this.view }
  }
  setView(v: View, ms = 0) {
    this.glide = null
    if (ms > 0 && !this.reducedMotion()) this.anim = { from: { ...this.view }, to: v, t0: performance.now(), ms }
    else {
      this.anim = null
      this.view = { ...v }
    }
    this.invalidate()
  }
  /** Pan by a fraction of the visible area and zoom by a factor about the canvas centre, adding to any nudge under way. */
  nudge(fx: number, fy: number, zoom: number) {
    const v = this.glide?.to ?? this.anim?.to ?? this.view
    const { availW, availH } = clampViewport(this.W, this.H, this.rightPad)
    const step = Math.min(availW, availH) / v.k
    const k = Math.max(MIN_K, Math.min(MAX_K, v.k * zoom))
    const next = { cx: v.cx + fx * step, cy: v.cy + fy * step, k }
    if (this.reducedMotion()) {
      this.setView(next, 0)
      return
    }
    this.anim = null
    this.glide = { to: next, at: this.glide?.at ?? performance.now() }
    this.invalidate()
  }
  /** Zoom by `factor` around the centre of the visible canvas area (clear of any right panel). */
  zoomBy(factor: number) {
    const v = this.glide?.to ?? this.anim?.to ?? this.view
    const { availW } = clampViewport(this.W, this.H, this.rightPad)
    const k = Math.max(MIN_K, Math.min(MAX_K, v.k * factor))
    const offset = availW / 2 - this.W / 2
    const next: View = { cx: v.cx + offset * (1 / v.k - 1 / k), cy: v.cy, k }
    if (this.reducedMotion()) {
      this.setView(next, 0)
      return
    }
    this.anim = null
    this.glide = { to: next, at: this.glide?.at ?? performance.now() }
    this.invalidate()
  }
  /** Fly to frame the entire library. */
  fitAll(ms = 700, maxK = 2.6) {
    if (this.m?.nodes.length) this.frame(this.m.nodes, ms, maxK)
  }
  /** Fly so that `points` fill the visible area (the canvas minus the right panel), zooming in no further than maxK. */
  frame(points: XY[], ms: number, maxK: number) {
    if (points.length) this.setView(this.viewFor(points, maxK), ms)
  }
  /**
   * Pan (same zoom) so the node sits in the visible area, if it is outside it. A running flight is judged by where it
   * lands, so a flight that will show the node (a search preview) is left to finish.
   */
  ensureVisible(id: number, ms: number) {
    const n = this.m?.byId.get(id)
    if (!n) return
    const v = this.anim?.to ?? this.view
    const { availW, availH } = clampViewport(this.W, this.H, this.rightPad)
    const sx = (n.x - v.cx) * v.k + this.W / 2
    const sy = (n.y - v.cy) * v.k + this.H / 2
    const margin = Math.min(40, availW / 4, availH / 4)
    if (sx >= margin && sx <= availW - margin && sy >= margin && sy <= availH - margin) return
    this.setView({ k: v.k, cx: n.x + (this.W / 2 - availW / 2) / v.k, cy: n.y }, ms)
  }
  screenOf(id: number): XY | null {
    const n = this.m?.byId.get(id)
    return n ? this.toScreen(n) : null
  }
  /** The label and card boxes drawn last frame, in canvas px (for web/bench). */
  labelBoxes() {
    return this.labels.map(l => ({ id: l.n.id, x: l.x, y: l.y, w: l.w, h: l.h }))
  }
  hasModel() {
    return this.m !== null
  }

  private viewFor(points: XY[], maxK: number): View {
    return computeViewFor(points, this.W, this.H, this.rightPad, maxK)
  }

  private invalidate() {
    if (!this.raf) this.raf = requestAnimationFrame(t => this.tick(t))
  }

  private tick(now: number) {
    this.raf = 0
    if (this.anim) {
      const t = Math.min(1, (now - this.anim.t0) / this.anim.ms)
      this.view = tweenView(this.anim.from, this.anim.to, t)
      if (t >= 1) this.anim = null
    }
    if (this.glide) {
      const g = this.glide
      const f = 1 - Math.exp(-Math.max(0, Math.min(50, now - g.at)) / GLIDE_MS)
      const lk = Math.log(this.view.k) + (Math.log(g.to.k) - Math.log(this.view.k)) * f
      this.view = { cx: this.view.cx + (g.to.cx - this.view.cx) * f, cy: this.view.cy + (g.to.cy - this.view.cy) * f, k: Math.exp(lk) }
      g.at = now
      const k = this.view.k
      if (Math.hypot(g.to.cx - this.view.cx, g.to.cy - this.view.cy) * k < 0.5 && Math.abs(Math.log(g.to.k / k)) < 0.002) {
        this.view = { ...g.to }
        this.glide = null
      }
    }
    const t0 = performance.now()
    this.draw(now)
    this.frameMs.push(performance.now() - t0)
    if (this.frameMs.length > 4000) this.frameMs.splice(0, 2000)
    if (this.spawn && spawnDone(this.spawn, now)) this.spawn = null
    if (this.pulse && now - this.pulse.t0 >= PULSE_MS) this.pulse = null
    if (this.anim || this.glide || this.spawn || this.pulse || (!this.reducedMotion() && this.ghost && now - this.ghostAt < GHOST_BREATHE_MS))
      this.invalidate()
  }

  private draw(now: number) {
    const { ctx, W, H, m } = this
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0)
    if (!m) {
      ctx.fillStyle = C.chrome
      ctx.fillRect(0, 0, W, H)
      return
    }
    const z = zoomLevels(this.view.k)
    let hl: Highlight = null
    if (this.hover !== null && m.byId.has(this.hover)) {
      const focus = this.hover
      const linked = new Set<number>(m.linkNeighbors.get(focus) ?? [])
      hl = { path: new Set(pathToCore(m, focus)), linked, focus }
    }
    drawBackground(ctx, W, H, m, this.toScreen, z, hl !== null)
    const pos = drawGraph(ctx, W, H, m, this.toScreen, z, hl, this.selected, this.spawn, now)
    if (this.pulse) drawPulse(ctx, m, pos, z, this.pulse, now)
    const forced = new Set<number>()
    if (hl) for (const id of [...hl.path, ...hl.linked]) forced.add(id)
    if (this.selected !== null) forced.add(this.selected)
    const reserved = [...this.coverRects]
    if (this.rightPad > 0) reserved.push({ x: W - this.rightPad, y: 0, w: this.rightPad, h: H })
    if (this.ghost) reserved.push(ghostBox(ctx, this.ghost, this.toScreen, z))
    const labels = placeLabels(ctx, m, n => pos.get(n.id)!, W, H, z, forced, reserved).filter(l => pos.get(l.n.id)!.a >= 1)
    drawLabels(ctx, labels, hl ? new Set([...hl.path, ...hl.linked]) : null, this.selected)
    if (this.ghost) drawGhost(ctx, this.ghost, this.toScreen, z, this.reducedMotion() ? GHOST_BREATHE_MS : now - this.ghostAt)
    this.labels = labels
    this.labelled = labels.map(l => l.n.id)
    if (!this.labelTimer)
      this.labelTimer = window.setTimeout(() => {
        this.labelTimer = 0
        const key = this.labelled.join(',')
        if (key === this.reported) return
        this.reported = key
        this.ev.onLabels(this.labelled)
      }, LABEL_REPORT_MS)
  }

  destroy() {
    cancelAnimationFrame(this.raf)
    clearTimeout(this.labelTimer)
    window.removeEventListener('scroll', this.onScroll, { capture: true })
    window.removeEventListener('resize', this.onScroll)
    this.ro.disconnect()
    this.canvas.remove()
  }
}
