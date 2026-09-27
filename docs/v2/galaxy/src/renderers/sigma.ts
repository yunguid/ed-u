// (a) sigma.js v3 + graphology: nodes and edges in WebGL (cross-links via @sigma/edge-curve).
// Nebulae/starfield are painted on a canvas under sigma and labels/cards on a canvas above it, using the
// same placer as the canvas renderer, because sigma's built-in label grid cannot draw cards or guarantee no overlap.
import EdgeCurveProgram from '@sigma/edge-curve'
import Graph from 'graphology'
import Sigma from 'sigma'
import type { EdgeProgramType } from 'sigma/rendering'
import type { XY } from '../layout.ts'
import { drawBackground, starSprite, type Highlight } from '../paint.ts'
import { BRIGHT, C, drawLabels, hexRgb, hue, pathToRoot, placeLabels, spawnDone, spawnState, zoomLevels, type Model, type Spawn } from '../scene.ts'
import { MAX_K, MIN_K, tweenView, type GalaxyRenderer, type RendererEvents, type View } from './types.ts'

type NA = { x: number; y: number; size: number; color: string; zIndex: number; depth: number; subject: number }
type EA = { size: number; color: string; type: string; curvature?: number; kind: 'tree' | 'cross' | 'spoke'; zIndex: number }

const SIZE = [7, 8, 4.6, 2.8, 1.9, 1.6]

/** sigma blends with gl.blendFunc(ONE, ONE_MINUS_SRC_ALPHA) (sigma.esm.js), i.e. it expects premultiplied colours. */
function pm(h: string, a: number): string {
  const [r, g, b] = hexRgb(h)
  return `rgba(${Math.round(r * a)},${Math.round(g * a)},${Math.round(b * a)},${a})`
}

export class SigmaGalaxy implements GalaxyRenderer {
  private graph = new Graph<NA, EA>({ multi: false, type: 'undirected' })
  private sigma: Sigma<NA, EA>
  private bg: HTMLCanvasElement
  private fg: HTMLCanvasElement
  private m: Model | null = null
  private spawn: Spawn | null = null
  private selected: string | null = null
  private hover: string | null = null
  private hl: Highlight = null
  private anim = 0
  private spawnRaf = 0
  private tBefore = 0
  frameMs: number[] = []

  constructor(private host: HTMLElement, private ev: RendererEvents) {
    const mk = (z: number, pe: boolean) => {
      const c = document.createElement('canvas')
      c.style.cssText = `position:absolute;inset:0;width:100%;height:100%;z-index:${z};pointer-events:${pe ? 'auto' : 'none'}`
      host.appendChild(c)
      return c
    }
    this.bg = mk(0, false)
    const box = document.createElement('div')
    box.style.cssText = 'position:absolute;inset:0;z-index:1'
    host.appendChild(box)
    this.fg = mk(2, false)
    this.sigma = new Sigma<NA, EA>(this.graph, box, {
      renderLabels: false,
      renderEdgeLabels: false,
      enableEdgeEvents: false,
      autoRescale: false,
      autoCenter: false,
      zIndex: true,
      defaultEdgeType: 'line',
      edgeProgramClasses: { curved: EdgeCurveProgram as unknown as EdgeProgramType<NA, EA> },
      hideEdgesOnMove: false,
      nodeReducer: (node, d) => {
        if (!this.hl) return d
        const on = this.hl.path.has(node) || this.hl.linked.has(node)
        return on ? { ...d, zIndex: 10 } : { ...d, color: pm(C.text, 0.08) }
      },
      edgeReducer: (edge, d) => {
        if (!this.hl) return d
        const [a, b] = this.graph.extremities(edge)
        if (d.kind === 'tree' && this.hl.path.has(a) && this.hl.path.has(b)) return { ...d, color: C.yellow, size: 2, zIndex: 5 }
        if (d.kind === 'cross' && (a === this.hl.focus || b === this.hl.focus)) return { ...d, color: pm(C.text, 0.75), size: 1.5, zIndex: 5 }
        return { ...d, color: pm(C.text, 0.03) }
      },
    })
    this.sigma.on('beforeRender', () => {
      this.tBefore = performance.now()
    })
    this.sigma.on('afterRender', () => {
      this.drawOverlays()
      this.frameMs.push(performance.now() - this.tBefore)
      if (this.frameMs.length > 2000) this.frameMs.splice(0, 1000)
    })
    this.sigma.on('enterNode', ({ node }) => this.setHover(node))
    this.sigma.on('leaveNode', () => this.setHover(null))
    this.sigma.on('clickNode', ({ node }) => this.ev.onSelect(node))
    this.sigma.on('clickStage', () => this.ev.onSelect(null))
  }

  /** Current zoom in px per world unit, measured through sigma's own transform (its normalisation depends on the graph extent). */
  private kNow(): number {
    const a = this.sigma.graphToViewport({ x: 0, y: 0 })
    const b = this.sigma.graphToViewport({ x: 1000, y: 0 })
    return Math.hypot(b.x - a.x, b.y - a.y) / 1000
  }
  /** px per world unit at camera ratio 1. */
  private k1(): number {
    return this.kNow() * this.sigma.getCamera().getState().ratio
  }

  private toScreen = (p: XY): XY => this.sigma.graphToViewport({ x: p.x, y: -p.y })

  private drawOverlays() {
    const m = this.m
    if (!m) return
    const dpr = window.devicePixelRatio || 1
    const { width: W, height: H } = this.sigma.getDimensions()
    for (const c of [this.bg, this.fg])
      if (c.width !== Math.round(W * dpr)) {
        c.width = Math.round(W * dpr)
        c.height = Math.round(H * dpr)
      }
    const z = zoomLevels(this.getView().k)
    const bctx = this.bg.getContext('2d')!
    bctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    drawBackground(bctx, W, H, m, this.toScreen, z, this.hl !== null)
    // WebGL circles have no glow: paint halos for learned topics and subject cores underneath them
    bctx.globalCompositeOperation = 'lighter'
    for (const n of m.nodes) {
      if (!(n.depth <= 1 || (n.depth >= 3 && n.state === 'learned')) || !this.graph.hasNode(n.id)) continue
      const d = this.sigma.getNodeDisplayData(n.id)
      if (!d) continue
      const p = this.sigma.framedGraphToViewport(d)
      if (p.x < -40 || p.y < -40 || p.x > W + 40 || p.y > H + 40) continue
      const S = this.sigma.scaleSize(d.size) * 5
      bctx.globalAlpha = this.hl && !this.hl.path.has(n.id) && !this.hl.linked.has(n.id) ? 0.15 : 0.9
      bctx.drawImage(starSprite(n.depth === 0 ? C.text : hue(n.subject), true), p.x - S / 2, p.y - S / 2, S, S)
    }
    bctx.globalAlpha = 1
    bctx.globalCompositeOperation = 'source-over'
    const ctx = this.fg.getContext('2d')!
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, W, H)
    if (this.selected && this.graph.hasNode(this.selected)) {
      const d = this.sigma.getNodeDisplayData(this.selected)!
      const p = this.sigma.framedGraphToViewport(d)
      ctx.lineWidth = 2
      ctx.strokeStyle = C.yellow
      ctx.beginPath()
      ctx.arc(p.x, p.y, this.sigma.scaleSize(d.size) + 5, 0, Math.PI * 2)
      ctx.stroke()
    }
    const forced = new Set<string>()
    if (this.hl) for (const id of [...this.hl.path, ...this.hl.linked]) forced.add(id)
    if (this.selected) forced.add(this.selected)
    const now = performance.now()
    const placed = placeLabels(
      ctx,
      m,
      n => {
        const a = this.graph.hasNode(n.id) ? this.graph.getNodeAttributes(n.id) : { x: n.x, y: -n.y }
        return this.sigma.graphToViewport({ x: a.x, y: a.y })
      },
      W,
      H,
      z,
      forced,
    ).filter(p => !this.spawn?.from.has(p.n.id) || spawnState(this.spawn, p.n.id, 0, 0, now).a >= 1)
    drawLabels(ctx, placed, this.hl ? new Set([...this.hl.path, ...this.hl.linked]) : null, this.selected, this.hl !== null)
  }

  private nodeAttrs(n: Model['nodes'][number], x: number, y: number): NA {
    const learned = n.state === 'learned'
    const b = n.depth <= 2 ? 1 : BRIGHT[n.state]
    return {
      x,
      y: -y,
      size: SIZE[Math.min(n.depth, 5)] * (learned && n.depth >= 3 ? 1.25 : 1),
      color: n.depth === 0 ? C.text : pm(hue(n.subject), b),
      zIndex: 5 - n.depth,
      depth: n.depth,
      subject: n.subject,
    }
  }

  setModel(m: Model, spawn: Spawn | null) {
    this.m = m
    this.spawn = spawn
    const g = this.graph
    for (const n of m.nodes) {
      const from = spawn?.from.get(n.id)
      const a = this.nodeAttrs(n, from?.x ?? n.x, from?.y ?? n.y)
      if (g.hasNode(n.id)) g.replaceNodeAttributes(n.id, a)
      else g.addNode(n.id, a)
    }
    for (const [a, b] of m.treeEdges) {
      const key = `t${a.id}|${b.id}`
      if (g.hasEdge(key)) continue
      const spoke = a.depth === 0
      g.addEdgeWithKey(key, a.id, b.id, { size: 1, color: spoke ? pm(C.text, 0.07) : pm(hue(b.subject), 0.26), type: 'line', kind: spoke ? 'spoke' : 'tree', zIndex: 0 })
    }
    for (const [a, b] of m.links) {
      const key = `x${a.id}|${b.id}`
      if (g.hasEdge(key) || g.hasEdge(a.id, b.id)) continue
      g.addEdgeWithKey(key, a.id, b.id, { size: 1, color: pm(C.text, 0.1), type: 'curved', curvature: 0.35, kind: 'cross', zIndex: 0 })
    }
    if (spawn) this.runSpawn()
    const k1 = this.k1()
    this.sigma.setSettings({ minCameraRatio: k1 / MAX_K, maxCameraRatio: k1 / MIN_K })
  }

  private runSpawn() {
    cancelAnimationFrame(this.spawnRaf)
    const step = (now: number) => {
      const sp = this.spawn
      const m = this.m
      if (!sp || !m) return
      for (const id of sp.from.keys()) {
        const n = m.byId.get(id)!
        const s = spawnState(sp, id, n.x, n.y, now)
        this.graph.mergeNodeAttributes(id, { x: s.x, y: -s.y, size: SIZE[Math.min(n.depth, 5)] * (0.3 + 0.7 * s.a) })
      }
      if (spawnDone(sp, now)) {
        this.spawn = null
        this.sigma.refresh()
      } else this.spawnRaf = requestAnimationFrame(step)
    }
    this.spawnRaf = requestAnimationFrame(step)
  }

  setSelected(id: string | null) {
    this.selected = id
    this.sigma.scheduleRender()
  }
  setHover(id: string | null) {
    this.hover = id
    if (id && this.m?.byId.has(id)) {
      const m = this.m
      const linked = new Set<string>()
      for (const [a, b] of m.links) {
        if (a.id === id) linked.add(b.id)
        if (b.id === id) linked.add(a.id)
      }
      this.hl = { path: new Set(pathToRoot(m, id)), linked, focus: id }
    } else this.hl = null
    this.ev.onHover?.(id)
    this.sigma.refresh({ skipIndexation: true })
  }

  getView(): View {
    const cam = this.sigma.getCamera().getState()
    const W = this.sigma.getDimensions()
    const c = this.sigma.viewportToGraph({ x: W.width / 2, y: W.height / 2 })
    return { cx: c.x, cy: -c.y, k: this.k1() / cam.ratio }
  }

  setView(v: View, ms = 0) {
    cancelAnimationFrame(this.anim)
    const k1 = this.k1()
    const apply = (w: View) => {
      const cam = this.sigma.getCamera()
      const f = this.sigma.viewportToFramedGraph(this.sigma.graphToViewport({ x: w.cx, y: -w.cy }))
      cam.setState({ x: f.x, y: f.y, ratio: k1 / w.k })
    }
    if (ms <= 0) return apply(v)
    const from = this.getView()
    const t0 = performance.now()
    const step = (now: number) => {
      const t = Math.min(1, (now - t0) / ms)
      apply(tweenView(from, v, t))
      if (t < 1) this.anim = requestAnimationFrame(step)
    }
    this.anim = requestAnimationFrame(step)
  }

  destroy() {
    cancelAnimationFrame(this.anim)
    cancelAnimationFrame(this.spawnRaf)
    this.sigma.kill()
    this.host.innerHTML = ''
  }
}
