import { useEffect, useMemo, useRef, useState } from 'react'
import { makeLibrary, makeStress, newArea, newChildren, newSubject, type Library } from './data.ts'
import { grow } from './grow.ts'
import { displacement, insert, layoutAll, type Positions, type XY } from './layout.ts'
import { CanvasGalaxy } from './renderers/canvas.ts'
import { FlowGalaxy, type FlowHandle } from './renderers/FlowGalaxy.tsx'
import { SigmaGalaxy } from './renderers/sigma.ts'
import { fitView, type GalaxyRenderer, type View } from './renderers/types.ts'
import { assignHues, buildModel, hue, pathToRoot, STATE_COLOR, STATE_LABEL, zoomName, type Model, type Spawn } from './scene.ts'

type Kind = 'canvas' | 'sigma' | 'flow'
const params = new URLSearchParams(location.search)
const KIND = (params.get('r') ?? 'canvas') as Kind
const SET = (['stress', 'huge', 'grown', 'grownfresh'] as const).find(x => x === params.get('set')) ?? 'lib'
const merge = (a: Library, b: Library): Library => ({ nodes: [...a.nodes, ...b.nodes], links: [...a.links, ...b.links] })

type Handle = {
  ready: boolean
  renderer: Kind
  set: string
  n: number
  links: number
  layoutMs: number
  getView(): View
  setView(v: View, ms?: number): void
  fit(): View
  viewFor(level: 'far' | 'mid' | 'near'): View
  insert(kind: 'subject' | 'area' | 'topic' | 'expand'): unknown
  frameMs(): number[]
  hover(id: string | null): void
  select(id: string | null): void
  screenOf(id: string): XY
}
declare global {
  interface Window {
    __galaxy: Handle
  }
}

export default function App() {
  const t0 = useRef(performance.now())
  const initial = useMemo(() => {
    if (SET === 'grown' || SET === 'grownfresh') {
      const g = grow()
      return { lib: g.lib, pos: SET === 'grown' ? g.pos : layoutAll(g.lib, { useLinks: true }).pos, layoutMs: 0 }
    }
    const lib = SET === 'stress' ? makeStress() : SET === 'huge' ? makeStress(11, true) : makeLibrary()
    const a = performance.now()
    const { pos } = layoutAll(lib, { useLinks: true })
    return { lib, pos, layoutMs: performance.now() - a }
  }, [])
  const [lib, setLib] = useState<Library>(initial.lib)
  const [pos, setPos] = useState<Positions>(initial.pos)
  const [spawn, setSpawn] = useState<Spawn | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [zoom, setZoom] = useState('far')
  const [toast, setToast] = useState<string | null>(null)
  const model = useMemo(() => {
    assignHues(lib, pos)
    return buildModel(lib, pos)
  }, [lib, pos])
  const host = useRef<HTMLDivElement>(null)
  const r = useRef<GalaxyRenderer | null>(null)
  const flow = useRef<FlowHandle>(null)
  const state = useRef({ lib, pos, model })
  useEffect(() => {
    state.current = { lib, pos, model }
  })

  const view = (): View => (KIND === 'flow' ? flow.current!.getView() : r.current!.getView())
  const setView = (v: View, ms = 0) => (KIND === 'flow' ? flow.current!.setView(v, ms) : r.current!.setView(v, ms))
  const box = () => host.current!.getBoundingClientRect()

  // imperative renderers
  useEffect(() => {
    if (KIND === 'flow' || !host.current) return
    const ev = { onSelect: setSelected }
    r.current = KIND === 'sigma' ? new SigmaGalaxy(host.current, ev) : new CanvasGalaxy(host.current, ev)
    return () => {
      r.current?.destroy()
      r.current = null
    }
  }, [])
  useEffect(() => {
    r.current?.setModel(model, spawn)
  }, [model, spawn])
  useEffect(() => {
    r.current?.setSelected(selected)
  }, [selected])

  // first view + the benchmark handle
  useEffect(() => {
    const b = box()
    const doInsert = (kind: 'subject' | 'area' | 'topic' | 'expand') => {
      const { lib, pos } = state.current
      const add =
        kind === 'subject'
          ? newSubject(lib)
          : kind === 'area'
            ? newArea(lib, 's2')
            : kind === 'topic'
              ? newChildren(lib, 's0a0', 1, 'New topic')
              : newChildren(lib, lib.nodes.find(n => n.depth === 3 && !lib.nodes.some(m => m.parent === n.id) && n.subject === 1)!.id, 6, 'Concept')
      const full = merge(lib, add)
      const res = insert(full, pos)
      const disp = displacement(pos, res.pos)
      // each new node starts at its nearest already-placed ancestor, deeper levels a little later
      const byId = new Map(full.nodes.map(n => [n.id, n]))
      const from = new Map<string, XY>()
      const delay = new Map<string, number>()
      const rootDepth = Math.min(...add.nodes.map(n => n.depth))
      for (const n of add.nodes) {
        let p = n.parent
        while (p && !pos.has(p)) p = byId.get(p)?.parent ?? null
        from.set(n.id, pos.get(p!)!)
        delay.set(n.id, (n.depth - rootDepth) * 160)
      }
      // camera: frame the parent and the new nodes
      const pts = [...add.nodes.map(n => res.pos.get(n.id)!), from.values().next().value!]
      const xs = pts.map(p => p.x)
      const ys = pts.map(p => p.y)
      const W = box().width
      const H = box().height
      const k = Math.min(3, Math.min((W - 300) / Math.max(80, Math.max(...xs) - Math.min(...xs)), (H - 260) / Math.max(80, Math.max(...ys) - Math.min(...ys))))
      setView({ cx: (Math.max(...xs) + Math.min(...xs)) / 2, cy: (Math.max(...ys) + Math.min(...ys)) / 2, k }, 700)
      setTimeout(() => {
        setSpawn({ from, delay, t0: performance.now(), dur: 900 })
        setLib(full)
        setPos(res.pos)
      }, 350)
      const out = { added: add.nodes.length, ms: res.stats.ms, fallback: res.stats.fallbackRelax, displacement: disp }
      setToast(`Placed ${add.nodes.length} new node${add.nodes.length === 1 ? '' : 's'} in ${res.stats.ms.toFixed(1)} ms · existing nodes moved: mean ${disp.mean.toFixed(2)}, max ${disp.max.toFixed(2)} units`)
      return out
    }
    const viewFor = (level: 'far' | 'mid' | 'near'): View => {
      const m = state.current.model
      const b = box()
      if (level === 'far') return fitView(m, b.width, b.height, 70)
      const s = m.byId.get('s0')!
      if (level === 'mid') {
        const sub = m.subjects.find(x => x.id === 's0')!
        return { cx: sub.cx, cy: sub.cy, k: Math.min(1.6, (b.height - 120) / (sub.r * 2)) }
      }
      const a = m.byId.get(s.kids[0])!
      const kids = a.kids.map(id => m.byId.get(id)!)
      const cx = (a.x + kids.reduce((q, n) => q + n.x, 0)) / (kids.length + 1)
      const cy = (a.y + kids.reduce((q, n) => q + n.y, 0)) / (kids.length + 1)
      return { cx, cy, k: 3.2 }
    }
    window.__galaxy = {
      ready: false,
      renderer: KIND,
      set: SET,
      n: initial.lib.nodes.length,
      links: initial.lib.links.length,
      layoutMs: initial.layoutMs,
      getView: view,
      setView,
      fit: () => {
        const v = fitView(state.current.model, box().width, box().height, 70)
        setView(v)
        return v
      },
      viewFor,
      insert: doInsert,
      frameMs: () => r.current?.frameMs ?? [],
      hover: id => r.current?.setHover(id),
      select: id => setSelected(id),
      screenOf: id => {
        const v = view()
        const n = state.current.model.byId.get(id)!
        const bb = box()
        return { x: (n.x - v.cx) * v.k + bb.width / 2 + bb.left, y: (n.y - v.cy) * v.k + bb.height / 2 + bb.top }
      },
    }
    const start = () => {
      setView(fitView(state.current.model, b.width, b.height, 70))
      requestAnimationFrame(() =>
        requestAnimationFrame(() => {
          window.__galaxy.ready = true
          ;(window.__galaxy as unknown as { firstFrameMs: number }).firstFrameMs = performance.now() - t0.current
        }),
      )
    }
    if (KIND === 'flow') setTimeout(start, 50)
    else start()
    const iv = setInterval(() => setZoom(zoomName(view().k)), 250)
    return () => clearInterval(iv)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 5000)
    return () => clearTimeout(t)
  }, [toast])

  const sel = selected ? model.byId.get(selected) : null
  return (
    <div className="app">
      <header className="bar">
        <span className="brand">ed-u</span>
        <input className="bar__input" placeholder="Add to your library: a subject, or what you're learning and why" />
        <button className="bar__btn" onClick={() => window.__galaxy.insert('subject')}>
          Add
        </button>
        <nav className="bar__demo">
          <button onClick={() => window.__galaxy.insert('area')}>+ area</button>
          <button onClick={() => window.__galaxy.insert('topic')}>+ topic</button>
          <button onClick={() => window.__galaxy.insert('expand')}>Go deeper</button>
          <span className="sep" />
          {(['canvas', 'sigma', 'flow'] as Kind[]).map(k => (
            <a key={k} className={k === KIND ? 'on' : ''} href={`?r=${k}&set=${SET}`}>
              {k}
            </a>
          ))}
          <span className="sep" />
          {['lib', 'stress'].map(s => (
            <a key={s} className={s === SET ? 'on' : ''} href={`?r=${KIND}&set=${s}`}>
              {s === 'lib' ? `${initial.lib.nodes.length > 1000 ? '' : initial.lib.nodes.length + ' '}library` : '2k stress'}
            </a>
          ))}
        </nav>
      </header>
      <main className="stage">
        {KIND === 'flow' ? <FlowGalaxy model={model} spawn={spawn} selected={selected} onSelect={setSelected} handle={flow} /> : <div ref={host} className="host" />}
        {KIND === 'flow' ? <div ref={host} className="host host--ghost" /> : null}
        <Legend zoom={zoom} />
        {toast ? <div className="toast">{toast}</div> : null}
        {sel ? <Drawer m={model} id={sel.id} onClose={() => setSelected(null)} /> : null}
      </main>
    </div>
  )
}

function Legend({ zoom }: { zoom: string }) {
  return (
    <div className="legend">
      {(['not_ready', 'ready', 'in_progress', 'learned'] as const).map(s => (
        <span key={s} className="legend__item">
          <span className={`lglyph lglyph--${s}`} style={{ ['--c' as string]: STATE_COLOR[s] }} />
          {STATE_LABEL[s]}
        </span>
      ))}
      <span className="legend__item">
        <svg width="22" height="8" aria-hidden="true">
          <path d="M1 7 Q11 -1 21 7" fill="none" stroke="rgba(236,231,226,.45)" />
        </svg>
        Builds on
      </span>
      <span className="legend__zoom">{zoom}</span>
    </div>
  )
}

function Drawer({ m, id, onClose }: { m: Model; id: string; onClose: () => void }) {
  const n = m.byId.get(id)!
  const trail = pathToRoot(m, id).reverse().slice(1, -1).map(x => m.byId.get(x)!.title)
  const links = m.links.filter(([a, b]) => a.id === id || b.id === id).map(([a, b]) => (a.id === id ? b : a))
  return (
    <aside className="drawer">
      <button className="drawer__x" onClick={onClose} aria-label="Close">
        ×
      </button>
      <div className="drawer__trail" style={{ color: hue(n.subject) }}>
        {trail.join('  ›  ') || 'Library'}
      </div>
      <h2 className="drawer__title">{n.title}</h2>
      <div className="drawer__state">
        <span className={`lglyph lglyph--${n.state}`} style={{ ['--c' as string]: STATE_COLOR[n.state] }} /> {STATE_LABEL[n.state]}
      </div>
      <div className="drawer__card">
        <div className="drawer__h">Lesson</div>
        <p>This is the existing drawer: lesson generation, checkpoints and assignments live here.</p>
        <button className="drawer__cta">Generate lesson</button>
      </div>
      {n.kids.length ? (
        <>
          <div className="drawer__h">Inside {n.title}</div>
          <ul className="drawer__list">
            {n.kids.slice(0, 8).map(k => (
              <li key={k}>{m.byId.get(k)!.title}</li>
            ))}
          </ul>
        </>
      ) : null}
      {links.length ? (
        <>
          <div className="drawer__h">Builds on / related</div>
          <ul className="drawer__list">
            {links.map(l => (
              <li key={l.id}>
                <span style={{ color: hue(l.subject) }}>●</span> {l.title}
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </aside>
  )
}
