import { lazy, Suspense, useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { api, ApiError, onEvent, type Focus, type Ghost, type Graph, type LessonId } from './api'
import { ErrorBoundary } from './components/ErrorBoundary'
import { GalaxyView } from './galaxy/GalaxyView'
import { LessonQueue } from './LessonQueue'
import { NodePanel } from './node/NodePanel'
import { Composer } from './placement/Composer'

const Theater = lazy(() => import('./theater/Theater').then(m => ({ default: m.Theater })))

/** Widths of the node panel and of its Apply/Project task sheet over the right edge of the canvas (drawer.css);
 * the galaxy keeps its content, and the selected node, clear of them. */
const PANEL_WIDTH = 420
const TASK_SHEET_WIDTH = 760
const COMPACT_MEDIA = '(max-width: 767px)'

function subscribeCompactViewport(onStoreChange: () => void): () => void {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return () => {}
  const mq = window.matchMedia(COMPACT_MEDIA)
  mq.addEventListener('change', onStoreChange)
  return () => mq.removeEventListener('change', onStoreChange)
}

function getCompactViewport(): boolean {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia(COMPACT_MEDIA).matches
    : false
}

export default function App() {
  const [graph, setGraph] = useState<Graph | null>(null)
  const [graphError, setGraphError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [focus, setFocus] = useState<Focus | null>(null)
  const [ghost, setGhost] = useState<Ghost | null>(null)
  const [theater, setTheater] = useState<LessonId | null>(null)
  const [taskOpen, setTaskOpen] = useState(false)
  const [live, setLive] = useState(true)
  const compact = useSyncExternalStore(subscribeCompactViewport, getCompactViewport, () => false)
  const fetchSeq = useRef(0)
  const refreshTimer = useRef(0)
  /** The control that opened the Theater (the node panel's Watch lesson); the focus goes back to it on close. */
  const theaterOpener = useRef<HTMLElement | null>(null)

  const refresh = useCallback(async () => {
    const n = ++fetchSeq.current
    try {
      const g = await api.graph()
      if (n !== fetchSeq.current) return
      setGraph(g)
      setGraphError(null)
    } catch (e) {
      if (n !== fetchSeq.current) return
      console.error('ed-u: could not load /api/graph', e)
      setGraphError(e instanceof ApiError ? `The server answered ${e.status}: ${e.message}` : 'The ed-u server is not responding.')
    }
  }, [])

  const scheduleRefresh = useCallback(() => {
    clearTimeout(refreshTimer.current)
    refreshTimer.current = window.setTimeout(refresh, 150)
  }, [refresh])

  // The graph changes when a job ends (a placement's cross-links land with its link-pass job's end), when a
  // placement is undone and when an Apply/Project answer is graded (neither runs a job: Undo and "Other places" after
  // a branch was added; a graded attempt can move the node's stage); a node delete refetches from the panel. The
  // stream opening covers anything missed while it was down.
  useEffect(() => {
    const unsubscribe = onEvent(e => {
      if (e.type === 'connection') {
        setLive(e.open)
        if (e.open) scheduleRefresh()
      } else if (e.type === 'job' && (e.status === 'done' || e.status === 'error')) scheduleRefresh()
      else if ((e.type === 'placement' && e.status === 'undone') || (e.type === 'attempt' && e.status === 'graded'))
        scheduleRefresh()
    })
    return () => {
      unsubscribe()
      clearTimeout(refreshTimer.current)
    }
  }, [scheduleRefresh])

  const selected = graph?.nodes.some(n => n.id === selectedId) ? selectedId : null

  const openLesson = useCallback((id: LessonId) => {
    theaterOpener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setTheater(id)
  }, [])

  useEffect(() => {
    if (theater !== null || selected === null || taskOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !(e.target as HTMLElement).closest('input, textarea')) setSelectedId(null)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [theater, selected, taskOpen])

  const closeTheater = useCallback(() => {
    setTheater(null)
    refresh()
    theaterOpener.current?.focus()
  }, [refresh])

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">ed-u</span>
        {graph && <Composer graph={graph} onGhost={setGhost} onFocus={setFocus} onSelect={setSelectedId} />}
        <div className="topbar__status">
          {!live && <span className="live-off">Reconnecting to live updates</span>}
          <LessonQueue onSelect={setSelectedId} />
        </div>
      </header>
      <ErrorBoundary label="Canvas error" onReset={refresh}>
        <main className="canvas">
          {graphError && (
            <div className="banner" role="alert">
              <span>
                {graphError}
                {graph ? ' The library shown may be out of date.' : ''}
              </span>
              <button className="btn btn--quiet btn--small" onClick={refresh}>
                Retry
              </button>
            </div>
          )}
          {graph && (
            <GalaxyView
              graph={graph}
              selectedId={selected}
              onSelect={setSelectedId}
              focus={focus}
              ghost={ghost}
              rightPad={compact || selected === null ? 0 : taskOpen ? TASK_SHEET_WIDTH : PANEL_WIDTH}
            />
          )}
          {graph && selected !== null && (
            <NodePanel
              key={selected}
              nodeId={selected}
              graph={graph}
              onSelect={setSelectedId}
              onFocus={setFocus}
              onOpenLesson={openLesson}
              onTaskOpen={setTaskOpen}
              onDeleted={refresh}
            />
          )}
        </main>
      </ErrorBoundary>
      {theater !== null && (
        <ErrorBoundary key={theater} label="Lesson error" overlay onDismiss={closeTheater}>
          <Suspense fallback={<div className="theater theater--message" />}>
            <Theater lessonId={theater} onClose={closeTheater} />
          </Suspense>
        </ErrorBoundary>
      )}
    </div>
  )
}
