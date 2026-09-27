import type { Model, Spawn } from '../scene.ts'

export type View = { cx: number; cy: number; k: number }

/** What the app and the benchmark need from every renderer. */
export interface GalaxyRenderer {
  setModel(m: Model, spawn: Spawn | null): void
  setSelected(id: string | null): void
  setHover(id: string | null): void
  getView(): View
  setView(v: View, ms?: number): void
  destroy(): void
  /** JS time spent inside each frame's draw (ms). */
  frameMs: number[]
}

export type RendererEvents = {
  onSelect: (id: string | null) => void
  onHover?: (id: string | null) => void
}

export const MIN_K = 0.08
export const MAX_K = 7

export function fitView(m: Model, W: number, H: number, pad = 60): View {
  let x0 = Infinity
  let y0 = Infinity
  let x1 = -Infinity
  let y1 = -Infinity
  for (const n of m.nodes) {
    x0 = Math.min(x0, n.x)
    y0 = Math.min(y0, n.y)
    x1 = Math.max(x1, n.x)
    y1 = Math.max(y1, n.y)
  }
  const k = Math.min((W - pad * 2) / Math.max(1, x1 - x0), (H - pad * 2) / Math.max(1, y1 - y0))
  return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, k: Math.max(MIN_K, Math.min(MAX_K, k)) }
}

/** Camera tween in log-zoom space (feels uniform when zooming across levels). */
export function tweenView(a: View, b: View, t: number): View {
  const e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2
  const lk = Math.log(a.k) + (Math.log(b.k) - Math.log(a.k)) * e
  return { cx: a.cx + (b.cx - a.cx) * e, cy: a.cy + (b.cy - a.cy) * e, k: Math.exp(lk) }
}
