import { useCallback, useEffect, useRef, useState } from 'react'
import { onEvent, type Focus, type Ghost, type Graph, type PlacementEvent, type PlacementStatus } from '../api'
import { EmptyState, TopicForm, type Via } from '../EmptyState'
import { addTopic, getPlacement, listPlacements, undoPlacement, type Card, type PlacementRow, type StoredStatus } from './api'
import { PlacementCard, type Active } from './PlacementCard'
import './placement.css'

const RECENT = 8
/** Statuses after which Recent additions changes. */
const LISTED: PlacementStatus[] = ['awaiting_choice', 'applied', 'linked', 'failed', 'cancelled', 'undone']
const ENDED: PlacementStatus[] = ['applied', 'failed', 'cancelled', 'undone']
const PENDING: StoredStatus[] = ['locating', 'awaiting_choice', 'generating']

const ROW_STATUS: Record<StoredStatus, string> = {
  locating: 'finding a place',
  awaiting_choice: 'waiting for you',
  generating: 'writing',
  applied: 'added',
  failed: 'failed',
  cancelled: 'cancelled',
  undone: 'undone',
}

/** The galaxy's ghost star for a topic placement that has a place but no nodes yet (none for `exists`). */
function ghostOf(card: Card): Ghost | null {
  if (card.action === 'exists') return null
  return { anchorId: card.anchor?.at(-1)?.id ?? null, title: card.topic_title, umbrellaChildIds: card.umbrella?.moves.map(m => m.id) ?? [] }
}

/**
 * The latest placements. A pending one (waiting for a choice, or still running) opens its card, so a card closed or
 * replaced by a newer placement stays reachable; an added one flies to its node and offers Undo unless it only found
 * a topic that was already there, or the server would refuse the undo (a lesson or practice on a node it created).
 */
function RecentAdditions({
  rows,
  onOpen,
  onShow,
  onResume,
  onUndo,
}: {
  rows: PlacementRow[]
  /** The list is on screen: read it again (whether an undo is still possible changes with no placement event). */
  onOpen(): void
  onShow(row: PlacementRow): void
  onResume(row: PlacementRow): void
  onUndo(row: PlacementRow): Promise<void>
}) {
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    onOpen()
  }, [onOpen])
  if (rows.length === 0) return null
  return (
    <div className="recent">
      <h2 className="recent__title">Recent additions</h2>
      <ul>
        {rows.map(r => {
          const pending = PENDING.includes(r.status)
          const d = r.decision
          const found = (d?.chosen != null ? d.alternatives[d.chosen]?.action : d?.action) === 'exists'
          return (
            <li key={r.id} className="recent__row">
              <button
                type="button"
                className="recent__item"
                disabled={!pending && (r.focus_id === null || r.status !== 'applied')}
                onClick={() => (pending ? onResume(r) : onShow(r))}
              >
                <span className="recent__text">{r.kind === 'expand' ? `Deeper into ${r.decision?.topic_title ?? 'a topic'}` : r.text}</span>
                <span className={`recent__status recent__status--${r.status}`}>{found && r.status === 'applied' ? 'found' : ROW_STATUS[r.status]}</span>
              </button>
              {r.status === 'applied' && !found && r.undoable && (
                <button
                  type="button"
                  className="btn btn--quiet btn--small"
                  onClick={() => onUndo(r).then(() => setError(null), e => setError(`Undo failed: ${e instanceof Error ? e.message : e}`))}
                >
                  Undo
                </button>
              )}
            </li>
          )
        })}
      </ul>
      {error && <p className="form-error">{error}</p>}
    </div>
  )
}

/**
 * The add-a-topic composer: the top-bar box (typed or dictated), the placement card, and Recent additions with Undo.
 * It follows the latest placement, whichever tab or panel started it, and drives the galaxy's ghost and camera.
 * While the library is empty and nothing is being placed it shows the empty state instead of the top-bar box.
 */
export function Composer(p: { graph: Graph; onGhost(g: Ghost | null): void; onFocus(f: Focus): void; onSelect(id: number): void }) {
  const [active, setActiveState] = useState<Active | null>(null)
  const activeRef = useRef<Active | null>(null)
  const [recent, setRecent] = useState<PlacementRow[]>([])
  const { onGhost, onFocus, onSelect } = p

  const setActive = useCallback((a: Active | null) => {
    activeRef.current = a
    setActiveState(a)
  }, [])

  const loadRecent = useCallback(async () => {
    try {
      setRecent(await listPlacements(RECENT))
    } catch (e) {
      console.error('ed-u: could not load recent placements', e)
    }
  }, [])

  /** Fill in what events do not carry (the request text, the card after a reload, the focus node). */
  const refine = useCallback(
    async (id: number) => {
      try {
        const d = await getPlacement(id)
        const a = activeRef.current
        if (a?.id !== id) return
        setActive({ ...a, kind: d.kind, text: d.text, card: a.card ?? d.card, focusId: d.focus_id })
        if (!a.card && d.card && d.kind === 'topic' && PENDING.includes(d.status)) onGhost(ghostOf(d.card))
      } catch (e) {
        console.error(`ed-u: could not load placement ${id}`, e)
      }
    },
    [onGhost, setActive],
  )

  /** Show a pending placement's card again (after a reload, or from Recent additions); refine fills in the card. */
  const resume = useCallback(
    (r: PlacementRow) => {
      if (activeRef.current?.id === r.id) return
      setActive({ id: r.id, kind: r.kind, text: r.text, status: r.status, message: '', linked: null, card: null, focusId: null, startedAt: r.created_at * 1000 })
      onGhost(null) // the card it replaces may have drawn one
      refine(r.id)
    },
    [onGhost, refine, setActive],
  )

  const follow = useCallback(
    (e: PlacementEvent) => {
      let a = activeRef.current
      if (a?.id !== e.placement_id) {
        // a new placement: one started here, in another tab, or an expand from the node panel
        if (e.status !== 'locating' && !(e.kind === 'expand' && e.status === 'generating')) return
        a = { id: e.placement_id, kind: e.kind, text: '', status: e.status, message: e.message, linked: null, card: null, focusId: null, startedAt: Date.now() }
        onGhost(null) // the card it replaces may have drawn one; that placement stays in Recent additions
        refine(e.placement_id)
      }
      const card = (e.card as Card | undefined) ?? a.card
      const next: Active =
        e.status === 'linked' ? { ...a, status: e.status, linked: e.message } : { ...a, status: e.status, message: e.message, card }
      setActive(next)
      if (e.status === 'applied') refine(e.placement_id)

      if (card && next.kind === 'topic' && (e.status === 'located' || e.status === 'awaiting_choice' || e.status === 'generating')) onGhost(ghostOf(card))
      if (ENDED.includes(e.status)) onGhost(null)
      // the camera eases out to the whole library while Claude looks for a place
      if (e.status === 'locating') onFocus({ ids: [], pulse: false, seq: Date.now() })
      if (e.status === 'located' && e.node_ids?.length) onFocus({ ids: e.node_ids, pulse: false, seq: Date.now() })
      if (e.status === 'applied' && card?.action === 'exists' && e.node_ids?.length) onFocus({ ids: e.node_ids, pulse: true, seq: Date.now() })
    },
    [onFocus, onGhost, refine, setActive],
  )

  useEffect(
    () =>
      onEvent(e => {
        if (e.type === 'connection') {
          if (e.open) loadRecent()
        } else if (e.type === 'placement') {
          follow(e)
          if (LISTED.includes(e.status)) loadRecent()
        }
      }),
    [follow, loadRecent],
  )

  // After a reload, pick the newest pending placement back up (an umbrella waits for Accept).
  useEffect(() => {
    let live = true
    listPlacements(RECENT).then(
      rows => {
        if (!live) return
        setRecent(rows)
        const pending = rows.find(r => PENDING.includes(r.status))
        if (pending && activeRef.current === null) resume(pending)
      },
      e => console.error('ed-u: could not load recent placements', e),
    )
    return () => {
      live = false
    }
  }, [resume])

  const submit = async (text: string, via: Via) => {
    const r = await addTopic(text, via)
    const a = activeRef.current
    if (a?.id === r.placement_id) setActive({ ...a, text })
    else setActive({ id: r.placement_id, kind: 'topic', text, status: 'locating', message: 'Finding a place', linked: null, card: null, focusId: null, startedAt: Date.now() })
  }

  const close = () => {
    setActive(null)
    onGhost(null)
  }

  const show = (id: number) => {
    onSelect(id)
    onFocus({ ids: [id], pulse: true, seq: Date.now() })
  }

  const empty = p.graph.nodes.length === 0 && active === null
  return (
    <div className="composer">
      {!empty && (
        <TopicForm
          onSubmit={submit}
          menu={
            <RecentAdditions
              rows={recent}
              onOpen={loadRecent}
              onShow={r => r.focus_id !== null && show(r.focus_id)}
              onResume={resume}
              onUndo={async r => {
                await undoPlacement(r.id)
                await loadRecent()
              }}
            />
          }
        />
      )}
      {active && <PlacementCard key={`${active.id}:${active.card ? (active.card.chosen ?? 'p') : '-'}`} active={active} onClose={close} onOpen={show} />}
      {empty && <EmptyState onSubmit={submit} />}
    </div>
  )
}
