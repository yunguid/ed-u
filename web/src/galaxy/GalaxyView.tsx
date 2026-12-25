import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { api, LEARNING_STAGE_LABEL, type Focus, type Ghost, type Graph, type GraphNode, type Stage } from '../api.ts'
import '../styles/galaxy.css'
import { CanvasGalaxy, type View } from './CanvasGalaxy.ts'
import { CORE, type Library, type Positions, type XY } from './layout.ts'
import { answered, ghostSpot, grow, sent, settle, type Growth, type Placed } from './place.ts'
import { buildModel, matchNodes } from './scene.ts'

/** Camera flight to new nodes, a focus or a ghost (ms). */
const FLY_MS = 700
/** New nodes start spawning this far into the flight, over SPAWN_MS (+ SPAWN_LEVEL_MS per level). */
const SPAWN_LEAD_MS = 350
const SPAWN_MS = 900
/** Closest zoom when framing new nodes (areas labelled), and a focus or search result (topic cards readable). */
const SPAWN_MAX_K = 2.2
const FOCUS_MAX_K = 2.6
/** Keyboard camera: a pan step as a fraction of the visible area, and a zoom step's factor. */
const PAN_STEP = 0.15
const ZOOM_STEP = 1.4
const PAN_KEYS: Record<string, [number, number]> = {
  ArrowUp: [0, -1], w: [0, -1], ArrowDown: [0, 1], s: [0, 1], ArrowLeft: [-1, 0], a: [-1, 0], ArrowRight: [1, 0], d: [1, 0],
}
const STAGES: Stage[] = ['new', 'started', 'learned', 'practiced', 'mastered']
const MAX_SEARCH_RESULTS = 8
const IS_MAC = navigator.userAgent.includes('Mac')

/** What the benchmarks and screenshot scripts drive (web/bench); not used by the app. */
type GalaxyHandle = {
  ready(): boolean
  getView(): View
  setView(v: View, ms?: number): void
  frameMs(): number[]
  screenOf(id: number): XY | null
  positions(): [number, XY][]
  labels(): { id: number; x: number; y: number; w: number; h: number }[]
}
declare global {
  interface Window {
    __galaxy?: GalaxyHandle
  }
}

/**
 * The library as one zoomable galaxy (docs/v2/architecture-v2.md, Galaxy). Places nodes the server has no position
 * for and stores them (POST /api/layout, insert-only), spawns them into view, draws a placement's ghost, flies to a
 * focus, and offers Cmd-K search plus an off-screen list of the labelled nodes for keyboards and screen readers.
 */
export function GalaxyView(p: {
  graph: Graph
  selectedId: number | null
  onSelect(id: number | null): void
  focus: Focus | null
  ghost: Ghost | null
  rightPad: number
}) {
  const hostRef = useRef<HTMLDivElement>(null)
  const legendRef = useRef<HTMLDivElement>(null)
  const searchBtnRef = useRef<HTMLButtonElement>(null)
  const galaxyRef = useRef<CanvasGalaxy | null>(null)
  const preSearchView = useRef<View | null>(null)
  /** Positions this tab placed that the graph does not show yet (POST in flight, or answered after the graph was read). */
  const ours = useRef(new Map<number, Placed>())
  /** The graph `ours` was last settled against (a redraw after an answer reuses it). */
  const settled = useRef<Graph | null>(null)
  /** Where each node is drawn, so a moved subtree animates from its old place. */
  const shown = useRef<Positions>(new Map())
  const grown = useRef<Growth | null>(null)
  const flownGhost = useRef('')
  /** The subject [ and ] last flew to. */
  const flownSubject = useRef<number | null>(null)
  const selectRef = useRef(p.onSelect)
  /** Bumped when POST /api/layout returns positions another tab stored first, to redraw with those. */
  const [adopted, setAdopted] = useState(0)
  const [labelled, setLabelled] = useState<number[]>([])
  const [announce, setAnnounce] = useState('')
  const [searching, setSearching] = useState(false)

  useEffect(() => {
    selectRef.current = p.onSelect
  })

  useEffect(() => {
    const g = new CanvasGalaxy(hostRef.current!, { onSelect: id => selectRef.current(id), onLabels: setLabelled }, [legendRef.current!])
    galaxyRef.current = g
    window.__galaxy = {
      ready: () => g.hasModel(),
      getView: () => g.getView(),
      setView: (v, ms) => g.setView(v, ms),
      frameMs: () => g.frameMs,
      screenOf: id => {
        const s = g.screenOf(id)
        const r = hostRef.current!.getBoundingClientRect()
        return s && { x: s.x + r.left, y: s.y + r.top }
      },
      positions: () => [...shown.current],
      labels: () => g.labelBoxes(),
    }
    return () => {
      g.destroy()
      galaxyRef.current = null
      delete window.__galaxy
    }
  }, [])

  // The client placement loop: place what has no position, spawn it, store it.
  useEffect(() => {
    const g = galaxyRef.current!
    if (settled.current !== p.graph) {
      settle(ours.current, p.graph)
      settled.current = p.graph
    }
    const growth = grow(p.graph, ours.current, shown.current)
    grown.current = growth
    shown.current = growth.pos
    g.setModel(buildModel(p.graph, growth.pos, growth.subjectHue))
    if (growth.placed.length) {
      const now = performance.now()
      g.startSpawn({ from: growth.from, delay: growth.delay, moved: growth.moved, t0: now + SPAWN_LEAD_MS, dur: SPAWN_MS })
      g.frame([...growth.placed.map(id => growth.pos.get(id)!), ...growth.from.values()], FLY_MS, SPAWN_MAX_K)
      setAnnounce(describePlaced(p.graph, growth.placed))
    }
    if (!growth.rows.length) return
    const rows = growth.rows
    sent(ours.current, rows)
    api.placePositions(rows).then(
      res => {
        if (answered(ours.current, res.positions)) setAdopted(n => n + 1)
      },
      e => {
        console.error('ed-u: POST /api/layout failed; these galaxy positions were not stored and are placed again on the next graph refresh', e)
        for (const r of rows) ours.current.delete(r.id)
      },
    )
  }, [p.graph, adopted])

  // A placement's ghost: drawn at its proposed spot; the camera flies there when the ghost changes.
  const ghostKey = p.ghost ? JSON.stringify(p.ghost) : ''
  useEffect(() => {
    const g = galaxyRef.current!
    const gr = grown.current!
    const ghost = p.ghost
    const spot = ghost && ghostSpot(gr.lib, gr.pos, ghost.anchorId, ghost.umbrellaChildIds)
    if (!ghost || !spot) {
      g.setGhost(null)
      flownGhost.current = ''
      return
    }
    const from = gr.pos.get(ghost.anchorId ?? CORE) ?? null
    const to = ghost.umbrellaChildIds.map(id => gr.pos.get(id)).filter(q => q !== undefined)
    g.setGhost({ ...spot, from, to, title: ghost.title })
    if (flownGhost.current !== ghostKey) {
      flownGhost.current = ghostKey
      g.frame([spot, ...(from ? [from] : []), ...to], FLY_MS, FOCUS_MAX_K)
    }
  }, [ghostKey, p.ghost, p.graph])

  // A focus (from the composer or the node panel): fly to frame it, pulse it on request. No ids frames the library.
  useEffect(() => {
    if (!p.focus) return
    const g = galaxyRef.current!
    const { lib, pos } = grown.current!
    const ids = p.focus.ids.filter(id => pos.has(id))
    g.frame(ids.length ? contextPoints(lib, pos, ids) : [...pos.values()], FLY_MS, FOCUS_MAX_K)
    if (p.focus.pulse && ids.length) g.pulseNodes(ids, FLY_MS * 0.6)
  }, [p.focus])

  useEffect(() => {
    const g = galaxyRef.current!
    g.setRightPad(p.rightPad)
    g.setSelected(p.selectedId)
    if (p.selectedId !== null) g.ensureVisible(p.selectedId, 400)
  }, [p.selectedId, p.rightPad])

  const openSearch = useCallback(() => {
    if (!preSearchView.current) preSearchView.current = galaxyRef.current?.getView() ?? null
    setSearching(true)
  }, [])

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      // not behind a modal (the lesson Theater): the search would take its keys while hidden under it
      if (document.querySelector('[aria-modal="true"]')) return
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        openSearch()
        return
      }
      // Camera keys: arrows/WASD pan, +/- zoom, 0 fits the library, [ and ] fly between subjects. Not while typing.
      const t = e.target as HTMLElement
      if (e.metaKey || e.ctrlKey || e.altKey || t.closest('input, textarea, select') || t.isContentEditable) return
      const g = galaxyRef.current!
      const { lib, pos } = grown.current!
      const key = e.key.length === 1 ? e.key.toLowerCase() : e.key
      const pan = PAN_KEYS[key]
      if (pan) g.nudge(pan[0] * PAN_STEP, pan[1] * PAN_STEP, 1)
      else if (key === '+' || key === '=') g.zoomBy(ZOOM_STEP)
      else if (key === '-' || key === '_') g.zoomBy(1 / ZOOM_STEP)
      else if (key === '0') g.fitAll(FLY_MS, FOCUS_MAX_K)
      else if (key === '[' || key === ']') {
        // around the core clockwise, so ] and [ step to a neighbouring galaxy
        const core = pos.get(CORE) ?? { x: 0, y: 0 }
        const angle = (id: number) => Math.atan2(pos.get(id)!.y - core.y, pos.get(id)!.x - core.x)
        const subjects = lib.nodes.filter(n => n.depth === 1 && pos.has(n.id)).map(n => n.id)
        if (!subjects.length) return
        subjects.sort((a, b) => angle(a) - angle(b))
        const i = subjects.indexOf(flownSubject.current ?? -1)
        const dir = key === ']' ? 1 : -1
        const id = subjects[i < 0 ? (dir > 0 ? 0 : subjects.length - 1) : (i + dir + subjects.length) % subjects.length]
        flownSubject.current = id
        g.frame(contextPoints(lib, pos, [id]), FLY_MS, FOCUS_MAX_K)
      } else return
      e.preventDefault()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [openSearch])

  const byId = useMemo(() => new Map(p.graph.nodes.map(n => [n.id, n])), [p.graph])
  const hover = (id: number | null) => galaxyRef.current?.setHover(id)
  const preview = (id: number | null) => {
    hover(id)
    if (id !== null && grown.current) galaxyRef.current?.frame(contextPoints(grown.current.lib, shown.current, [id]), FLY_MS, FOCUS_MAX_K)
  }

  const cancelSearch = () => {
    const prev = preSearchView.current
    preSearchView.current = null
    hover(null)
    setSearching(false)
    const g = galaxyRef.current
    if (prev && g) {
      const cur = g.getView()
      if (prev.cx !== cur.cx || prev.cy !== cur.cy || prev.k !== cur.k) g.setView(prev, FLY_MS)
    }
    searchBtnRef.current?.focus()
  }

  return (
    <div className="galaxy">
      <div ref={hostRef} className="galaxy__host" />
      {/* clear of the node panel and the task sheet over the canvas's right side (it wraps on a narrow canvas) */}
      <div
        ref={legendRef}
        className="galaxy__legend"
        style={p.rightPad > 0 ? { maxWidth: `calc(100% - ${32 + p.rightPad}px)` } : undefined}
      >
        {STAGES.map(s => (
          <span key={s} className="galaxy__legend-item">
            <span className={`sglyph sglyph--${s}`} aria-hidden="true" />
            {LEARNING_STAGE_LABEL[s]}
          </span>
        ))}
        <span className="galaxy__legend-item">
          <svg width="22" height="8" aria-hidden="true">
            <path d="M1 7 Q11 -1 21 7" fill="none" stroke="rgba(235,219,178,.45)" />
          </svg>
          Builds on, related
        </span>
        {/* the hint would wrap the legend onto a second row beside the node panel; the keys still work there */}
        {p.rightPad === 0 && (
          <span className="galaxy__legend-item galaxy__keys">
            <kbd>WASD</kbd> move <kbd>+</kbd>
            <kbd>−</kbd> zoom <kbd>0</kbd> all <kbd>[</kbd>
            <kbd>]</kbd> subjects
          </span>
        )}
        <div className="galaxy__controls">
          <div className="galaxy__zoom" role="group" aria-label="Zoom controls">
            <button
              type="button"
              className="galaxy__zoom-btn"
              aria-label="Zoom in"
              title="Zoom in (+)"
              onClick={() => galaxyRef.current?.zoomBy(ZOOM_STEP)}
            >
              +
            </button>
            <button
              type="button"
              className="galaxy__zoom-btn"
              aria-label="Zoom out"
              title="Zoom out (−)"
              onClick={() => galaxyRef.current?.zoomBy(1 / ZOOM_STEP)}
            >
              −
            </button>
            <button
              type="button"
              className="galaxy__zoom-btn galaxy__zoom-btn--fit"
              aria-label="Fit entire library"
              title="Fit entire library (0)"
              onClick={() => galaxyRef.current?.fitAll(FLY_MS, FOCUS_MAX_K)}
            >
              Fit
            </button>
          </div>
          <button ref={searchBtnRef} type="button" className="galaxy__search-btn" onClick={openSearch}>
            Search <kbd>{IS_MAC ? '⌘K' : 'Ctrl K'}</kbd>
          </button>
        </div>
      </div>
      {searching && (
        <Search
          graph={p.graph}
          byId={byId}
          onPreview={preview}
          onChoose={id => {
            preSearchView.current = null
            hover(null)
            setSearching(false)
            p.onSelect(id)
          }}
          onCancel={cancelSearch}
          onBlurClose={() => {
            preSearchView.current = null
            hover(null)
            setSearching(false)
          }}
        />
      )}
      <ul className="galaxy__sr" aria-label="Nodes in view">
        {labelled.map(id => {
          const n = byId.get(id)
          return (
            n && (
              <li key={id}>
                <button onFocus={() => hover(id)} onBlur={() => hover(null)} onClick={() => p.onSelect(id)}>
                  {n.title}, {LEARNING_STAGE_LABEL[n.stage]}
                  {n.parent_id !== null && `, in ${byId.get(n.parent_id)?.title}`}
                </button>
              </li>
            )
          )
        })}
      </ul>
      <p className="galaxy__sr" role="status" aria-live="polite">
        {announce}
      </p>
    </div>
  )
}

/** The node(s) with their children; a lone leaf with its parent, so the camera shows where it sits. */
function contextPoints(lib: Library, pos: Positions, ids: number[]): XY[] {
  const want = new Set(ids)
  for (const n of lib.nodes) if (n.parent !== null && ids.includes(n.parent)) want.add(n.id)
  if (want.size === 1) want.add(lib.nodes.find(n => n.id === ids[0])?.parent ?? CORE)
  return [...want].map(id => pos.get(id)).filter(q => q !== undefined)
}

function describePlaced(g: Graph, placed: number[]): string {
  const byId = new Map(g.nodes.map(n => [n.id, n]))
  const set = new Set(placed)
  const roots = placed.map(id => byId.get(id)!).filter(n => n.parent_id === null || !set.has(n.parent_id))
  const where = roots.slice(0, 3).map(n => (n.parent_id === null ? n.title : `${n.title} under ${byId.get(n.parent_id)!.title}`))
  const more = roots.length > 3 ? `, and ${roots.length - 3} more` : ''
  return `${placed.length} ${placed.length === 1 ? 'node' : 'nodes'} placed in the galaxy: ${where.join(', ')}${more}.`
}

function Search(p: {
  graph: Graph
  byId: Map<number, GraphNode>
  onPreview(id: number | null): void
  onChoose(id: number): void
  onCancel(): void
  onBlurClose(): void
}) {
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  const closingRef = useRef(false)
  const allResults = useMemo(() => matchNodes(p.graph.nodes, q), [p.graph.nodes, q])
  const results = useMemo(() => allResults.slice(0, MAX_SEARCH_RESULTS), [allResults])
  const pick = (i: number, list = results) => {
    setActive(i)
    p.onPreview(list[i]?.id ?? null)
  }
  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      closingRef.current = true
      p.onCancel()
      return
    }
    if (e.key === 'Enter' && results[active]) {
      closingRef.current = true
      p.onChoose(results[active].id)
    } else if (e.key === 'ArrowDown' && results.length) pick((active + 1) % results.length)
    else if (e.key === 'ArrowUp' && results.length) pick((active - 1 + results.length) % results.length)
    else return
    e.preventDefault()
  }
  const trail = (n: GraphNode) => {
    const out: string[] = []
    for (let c = n.parent_id === null ? undefined : p.byId.get(n.parent_id); c; c = c.parent_id === null ? undefined : p.byId.get(c.parent_id)) out.unshift(c.title)
    return out.join(' › ')
  }
  return (
    <div className="galaxy__search" role="dialog" aria-label="Search the library">
      <input
        className="galaxy__search-input"
        value={q}
        autoFocus
        placeholder="Search the library"
        role="combobox"
        aria-expanded={results.length > 0}
        aria-controls="galaxy-search-results"
        aria-activedescendant={results[active] ? `galaxy-result-${results[active].id}` : undefined}
        onChange={e => {
          const next = e.target.value
          setQ(next)
          pick(0, matchNodes(p.graph.nodes, next).slice(0, MAX_SEARCH_RESULTS))
        }}
        onKeyDown={onKey}
        onBlur={() => {
          if (!closingRef.current) p.onBlurClose()
        }}
      />
      {results.length > 0 && (
        <ul id="galaxy-search-results" className="galaxy__results" role="listbox">
          {results.map((n, i) => (
            <li
              key={n.id}
              id={`galaxy-result-${n.id}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? 'is-active' : ''}
              onMouseEnter={() => pick(i)}
              onMouseDown={e => {
                e.preventDefault()
                closingRef.current = true
                p.onChoose(n.id)
              }}
            >
              <span className="galaxy__result-title">{n.title}</span>
              <span className="galaxy__result-trail">{trail(n) || 'Subject'}</span>
            </li>
          ))}
        </ul>
      )}
      {allResults.length > MAX_SEARCH_RESULTS && (
        <p className="galaxy__more">
          Showing {MAX_SEARCH_RESULTS} of {allResults.length} matches
        </p>
      )}
      {q.trim() && !results.length && <p className="galaxy__noresult">Nothing in the library matches.</p>}
    </div>
  )
}
