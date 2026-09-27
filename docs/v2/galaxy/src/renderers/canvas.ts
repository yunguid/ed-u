// (b) Positions from the galaxy layout (d3-force only for fallback relaxation), drawn on one Canvas2D with
// sprites + batched paths; hit-testing through a d3-quadtree. Everything is imperative; React only mounts it.
import { quadtree, type Quadtree } from 'd3-quadtree'
import type { XY } from '../layout.ts'
import { drawBackground, drawGraph, type Highlight } from '../paint.ts'
import { drawLabels, pathToRoot, placeLabels, spawnDone, starPx, zoomLevels, type Model, type RNode, type Spawn } from '../scene.ts'
import { MAX_K, MIN_K, tweenView, type GalaxyRenderer, type RendererEvents, type View } from './types.ts'

export class CanvasGalaxy implements GalaxyRenderer {
  private canvas: HTMLCanvasElement
  private ctx: CanvasRenderingContext2D
  private m: Model | null = null
  private qt: Quadtree<RNode> | null = null
  private spawn: Spawn | null = null
  private view: View = { cx: 0, cy: 0, k: 0.5 }
  private anim: { from: View; to: View; t0: number; ms: number } | null = null
  private selected: string | null = null
  private hover: string | null = null
  private raf = 0
  private W = 0
  private H = 0
  private dpr = 1
  private ro: ResizeObserver
  frameMs: number[] = []

  constructor(private host: HTMLElement, private ev: RendererEvents) {
    this.canvas = document.createElement('canvas')
    this.canvas.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:grab'
    host.appendChild(this.canvas)
    this.ctx = this.canvas.getContext('2d')!
    this.ro = new ResizeObserver(() => this.resize())
    this.ro.observe(host)
    this.resize()
    this.bind()
  }

  private resize() {
    const r = this.host.getBoundingClientRect()
    this.dpr = window.devicePixelRatio || 1
    this.W = r.width
    this.H = r.height
    this.canvas.width = Math.round(r.width * this.dpr)
    this.canvas.height = Math.round(r.height * this.dpr)
    this.invalidate()
  }

  private toScreen = (p: XY): XY => ({ x: (p.x - this.view.cx) * this.view.k + this.W / 2, y: (p.y - this.view.cy) * this.view.k + this.H / 2 })
  private toWorld = (x: number, y: number): XY => ({ x: (x - this.W / 2) / this.view.k + this.view.cx, y: (y - this.H / 2) / this.view.k + this.view.cy })

  private pick(sx: number, sy: number): string | null {
    if (!this.qt) return null
    const w = this.toWorld(sx, sy)
    const r = 14 / this.view.k
    const hit = this.qt.find(w.x, w.y, r + 30 / this.view.k)
    if (!hit) return null
    const s = this.toScreen(hit)
    return Math.hypot(s.x - sx, s.y - sy) <= starPx(hit.depth, this.view.k) + 8 ? hit.id : null
  }

  private bind() {
    const c = this.canvas
    let drag: { x: number; y: number; cx: number; cy: number; moved: boolean } | null = null
    c.addEventListener('pointerdown', e => {
      c.setPointerCapture(e.pointerId)
      this.anim = null
      drag = { x: e.clientX, y: e.clientY, cx: this.view.cx, cy: this.view.cy, moved: false }
      c.style.cursor = 'grabbing'
    })
    c.addEventListener('pointermove', e => {
      const r = c.getBoundingClientRect()
      if (drag) {
        const dx = e.clientX - drag.x
        const dy = e.clientY - drag.y
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true
        this.view = { ...this.view, cx: drag.cx - dx / this.view.k, cy: drag.cy - dy / this.view.k }
        this.invalidate()
        return
      }
      const id = this.pick(e.clientX - r.left, e.clientY - r.top)
      if (id !== this.hover) {
        this.hover = id
        c.style.cursor = id ? 'pointer' : 'grab'
        this.ev.onHover?.(id)
        this.invalidate()
      }
    })
    c.addEventListener('pointerup', e => {
      const r = c.getBoundingClientRect()
      if (drag && !drag.moved) this.ev.onSelect(this.pick(e.clientX - r.left, e.clientY - r.top))
      drag = null
      c.style.cursor = this.hover ? 'pointer' : 'grab'
    })
    c.addEventListener('pointerleave', () => {
      if (this.hover) {
        this.hover = null
        this.ev.onHover?.(null)
        this.invalidate()
      }
    })
    c.addEventListener(
      'wheel',
      e => {
        e.preventDefault()
        this.anim = null
        const r = c.getBoundingClientRect()
        const sx = e.clientX - r.left
        const sy = e.clientY - r.top
        const before = this.toWorld(sx, sy)
        const f = Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0018))
        const k = Math.max(MIN_K, Math.min(MAX_K, this.view.k * f))
        this.view = { k, cx: before.x - (sx - this.W / 2) / k, cy: before.y - (sy - this.H / 2) / k }
        this.invalidate()
      },
      { passive: false },
    )
  }

  setModel(m: Model, spawn: Spawn | null) {
    this.m = m
    this.spawn = spawn
    this.qt = quadtree<RNode>().x(d => d.x).y(d => d.y).addAll(m.nodes)
    this.invalidate()
  }
  setSelected(id: string | null) {
    this.selected = id
    this.invalidate()
  }
  setHover(id: string | null) {
    this.hover = id
    this.invalidate()
  }
  getView() {
    return { ...this.view }
  }
  setView(v: View, ms = 0) {
    if (ms > 0) this.anim = { from: { ...this.view }, to: v, t0: performance.now(), ms }
    else {
      this.anim = null
      this.view = { ...v }
    }
    this.invalidate()
  }

  private invalidate() {
    if (!this.raf) this.raf = requestAnimationFrame(t => this.frame(t))
  }

  private frame(now: number) {
    this.raf = 0
    if (this.anim) {
      const t = Math.min(1, (now - this.anim.t0) / this.anim.ms)
      this.view = tweenView(this.anim.from, this.anim.to, t)
      if (t >= 1) this.anim = null
    }
    const t0 = performance.now()
    this.draw(now)
    this.frameMs.push(performance.now() - t0)
    if (this.frameMs.length > 2000) this.frameMs.splice(0, 1000)
    if (this.anim || !spawnDone(this.spawn, now)) this.invalidate()
    else if (this.spawn) this.spawn = null
  }

  private draw(now: number) {
    const { ctx, W, H, m } = this
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0)
    if (!m) return
    const z = zoomLevels(this.view.k)
    const focus = this.hover ?? null
    let hl: Highlight = null
    if (focus && m.byId.has(focus)) {
      const path = new Set(pathToRoot(m, focus))
      const linked = new Set<string>()
      for (const [a, b] of m.links) {
        if (a.id === focus) linked.add(b.id)
        if (b.id === focus) linked.add(a.id)
      }
      hl = { path, linked, focus }
    }
    drawBackground(ctx, W, H, m, this.toScreen, z, hl !== null)
    const pos = drawGraph(ctx, W, H, m, this.toScreen, z, hl, this.selected, this.spawn, now)
    const forced = new Set<string>()
    if (hl) {
      for (const id of hl.path) forced.add(id)
      for (const id of hl.linked) forced.add(id)
    }
    if (this.selected) forced.add(this.selected)
    const spawning = this.spawn !== null
    const placed = placeLabels(ctx, m, n => pos.get(n.id)!, W, H, z, forced).filter(p => !spawning || !this.spawn!.from.has(p.n.id) || (pos.get(p.n.id)?.a ?? 1) >= 1)
    drawLabels(ctx, placed, hl ? new Set([...hl.path, ...hl.linked]) : null, this.selected, hl !== null)
    ;(window as unknown as { __labels?: number }).__labels = placed.length
  }

  destroy() {
    cancelAnimationFrame(this.raf)
    this.ro.disconnect()
    this.canvas.remove()
  }
}
