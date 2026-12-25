import { useEffect, useState } from 'react'
import { api, errorMessage, formatElapsed, type PlacementStatus } from '../api'
import { MicButton } from '../voice/MicButton'
import { cancelPlacement, choosePlacement, expandNode, undoPlacement, type Card, type PathStep, type Pick, type PlacementAction } from './api'

/** The placement the card follows, merged from its events and GET /api/placements/{id}. */
export type Active = {
  id: number
  kind: 'topic' | 'expand'
  text: string
  status: PlacementStatus
  /** The latest status message; `linked` keeps the cross-link result apart so "Added N topics" stays visible. */
  message: string
  linked: string | null
  card: Card | null
  /** Where the galaxy flies after applying (the new branch's root, or the deepened node). */
  focusId: number | null
  startedAt: number
}

const IN_FLIGHT: PlacementStatus[] = ['locating', 'located', 'generating']

const PLACE_LABEL: Record<PlacementAction, string> = {
  new_subject: 'New subject',
  attach: 'Under',
  deepen: 'Deeper into',
  exists: 'Already in your library',
  umbrella: 'Umbrella over',
}

const STATUS_LABEL: Record<PlacementStatus, string> = {
  locating: 'Finding a place',
  located: 'Found a place',
  awaiting_choice: 'Your choice',
  generating: 'Writing the branch',
  applied: 'Added',
  linked: 'Added',
  failed: 'Failed',
  cancelled: 'Cancelled',
  undone: 'Undone',
}

const path = (p: PathStep[] | null) => (p ? p.map(s => s.title).join(' › ') : 'Top level')

/** Where a place is, in words: an umbrella names its subjects; a new subject its scaffold. */
function where(action: PlacementAction, anchor: PathStep[] | null, card: Card): string {
  if (action === 'umbrella') return card.umbrella ? card.umbrella.moves.map(m => m.title).join(', ') : path(anchor)
  if (action === 'new_subject') return card.scaffold.length ? `under ${card.scaffold.join(' › ')}` : card.topic_title
  return path(anchor)
}

function useNow(ticking: boolean) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!ticking) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [ticking])
  return now
}

/**
 * The placement card: where a topic is going and why, the learner context stored with it, the umbrella's subjects,
 * other places, and Put it here / Cancel / Undo. The parent remounts it (key) when the placement or its pick changes.
 */
export function PlacementCard({ active, onClose, onOpen }: { active: Active; onClose(): void; onOpen(id: number): void }) {
  const { card, status } = active
  const [context, setContext] = useState(card?.personal_context ?? '')
  /** The context last saved on the branch root from this card (null: not saved here). */
  const [saved, setSaved] = useState<string | null>(null)
  const [moving, setMoving] = useState(() => new Set(card?.umbrella?.moves.map(m => m.id)))
  const [showOthers, setShowOthers] = useState(false)
  const [whyOpen, setWhyOpen] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const inFlight = IN_FLIGHT.includes(status)
  const now = useNow(inFlight)
  const done = status === 'applied' || status === 'linked'
  const exists = done && card?.action === 'exists'
  const canEditContext = card !== null && card.action !== 'exists' && (status === 'awaiting_choice' || (done && card.action !== 'deepen' && active.focusId !== null))

  const run = async (name: string, fn: () => Promise<unknown>) => {
    setBusy(name)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const edits = (action: PlacementAction) => ({
    learner_context: context,
    ...(action === 'umbrella' ? { umbrella_child_ids: [...moving] } : {}),
  })

  const pick = (p: Pick, action: PlacementAction) =>
    run(`pick-${p}`, async () => {
      if (done) await undoPlacement(active.id)
      await choosePlacement(active.id, p, edits(action))
    })

  // Every place the learner could pick instead of the one being generated (after Undo, that one too).
  const places: { pick: Pick; action: PlacementAction; anchor: PathStep[] | null; why: string }[] = card
    ? [
        ...(card.chosen !== null || status === 'undone'
          ? [{ pick: 'proposed' as Pick, action: card.proposal.action, anchor: card.proposal.anchor, why: 'The first proposal.' }]
          : []),
        ...card.alternatives
          .map((a, i) => ({ pick: i as Pick, action: a.action, anchor: a.anchor, why: a.why_not }))
          .filter(a => a.pick !== card.chosen || status === 'undone'),
      ]
    : []
  const statusText = exists ? 'Found' : STATUS_LABEL[status]
  const message =
    (done || status === 'failed' || status === 'cancelled') && !exists && active.message ? `${active.message}${active.linked ? ` · ${active.linked}` : ''}` : ''
  const title = active.kind === 'expand' ? `Going deeper into ${card?.topic_title ?? '…'}` : active.text ? `“${active.text}”` : '…'
  const anchorId = card?.anchor?.at(-1)?.id ?? null

  return (
    <section className={`pcard pcard--${status}`} aria-label="Placement">
      {/* the section is not live: its elapsed timer would be read out every second */}
      <p className="pcard__live" aria-live="polite">
        {[statusText, message, error].filter(Boolean).join('. ')}
      </p>
      <header className="pcard__head">
        <span className={`pcard__status${inFlight ? ' shimmer' : ''}`}>{statusText}</span>
        {inFlight && <span className="pcard__time num">{formatElapsed(Math.max(0, now - active.startedAt))}</span>}
        <button className="icon-btn icon-btn--small pcard__close" aria-label="Close" onClick={onClose}>
          <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
            <path d="M2 2l8 8M10 2l-8 8" />
          </svg>
        </button>
      </header>
      <h2 className="pcard__title">{title}</h2>

      {card && (
        <div className="pcard__place">
          <span className="pcard__action">{PLACE_LABEL[card.action]}</span> <span className="pcard__path">{where(card.action, card.anchor, card)}</span>
        </div>
      )}
      {card?.rationale && (
        <button
          type="button"
          className={`pcard__why${whyOpen ? ' is-open' : ''}`}
          style={{ padding: 0, border: 0, background: 'none', textAlign: 'left' }}
          aria-expanded={whyOpen}
          title={whyOpen ? undefined : 'Show the whole reason'}
          onClick={() => setWhyOpen(o => !o)}
        >
          {card.rationale}
        </button>
      )}
      {card && card.chosen === null && card.raw_action === 'exists' && card.action === 'deepen' && (
        <p className="pcard__notes">It is already in your library but has little beneath it, so this adds more depth there.</p>
      )}

      {card?.umbrella && (
        <fieldset className="pcard__umbrella" disabled={status !== 'awaiting_choice'}>
          <legend>Moves under {card.topic_title}</legend>
          {[...card.umbrella.moves, ...card.umbrella.others].map(s => (
            <label key={s.id} className="pcard__check">
              <input
                type="checkbox"
                checked={moving.has(s.id)}
                onChange={e => {
                  const next = new Set(moving)
                  if (e.target.checked) next.add(s.id)
                  else next.delete(s.id)
                  setMoving(next)
                }}
              />
              <span>{s.title}</span>
              <span className="pcard__muted num">{s.total}</span>
            </label>
          ))}
        </fieldset>
      )}

      {card && card.action !== 'exists' && (canEditContext || context || card.inherited_context.length > 0) && (
        <div className="pcard__context">
          <label htmlFor={`pcard-context-${active.id}`}>Your context</label>
          <div className="pcard__context-row">
            <input
              id={`pcard-context-${active.id}`}
              value={context}
              disabled={!canEditContext || busy !== null}
              placeholder={canEditContext ? 'Anything about you that should shape this branch' : 'None'}
              onChange={e => setContext(e.target.value)}
            />
            {canEditContext && <MicButton disabled={busy !== null} onText={t => setContext(c => (c.trim() ? `${c.trim()} ${t}` : t))} />}
            {canEditContext && done && context !== (saved ?? card.personal_context) && (
              <button
                className="btn btn--quiet btn--small"
                disabled={busy !== null}
                onClick={() =>
                  run('context', async () => {
                    await api.patchNode(active.focusId as number, { learner_context: context })
                    setSaved(context)
                  })
                }
              >
                Save
              </button>
            )}
            {saved !== null && context === saved && <span className="pcard__muted">Saved</span>}
          </div>
          {card.inherited_context.length > 0 && <p className="pcard__muted">Already known: {card.inherited_context.join('; ')}</p>}
        </div>
      )}

      {message && <p className={`pcard__msg${status === 'failed' ? ' is-error' : ''}`}>{message}</p>}
      {error && <p className="form-error">{error}</p>}

      {showOthers && places.length > 0 && (
        <ul className="pcard__others">
          {places.map((pl, i) => (
            <li key={String(pl.pick)}>
              <span className="pcard__key num" aria-hidden="true">
                {i + 1}
              </span>
              <div className="pcard__other">
                <span className="pcard__action">{PLACE_LABEL[pl.action]}</span>{' '}
                <span className="pcard__path">
                  {pl.action === 'new_subject' ? card?.topic_title : pl.action === 'umbrella' ? (pl.anchor ? `subjects under ${path(pl.anchor)}` : 'top-level subjects') : path(pl.anchor)}
                </span>
                <p className="pcard__muted">{pl.why}</p>
              </div>
              <button className="btn btn--quiet btn--small" disabled={busy !== null} onClick={() => pick(pl.pick, pl.action)}>
                Put it here
              </button>
            </li>
          ))}
        </ul>
      )}

      <footer className="pcard__actions">
        {status === 'awaiting_choice' && (
          <button
            className="btn btn--primary btn--small"
            disabled={busy !== null || (card?.action === 'umbrella' && moving.size === 0)}
            onClick={() => pick(card?.chosen ?? 'proposed', card?.action ?? 'attach')}
          >
            Put it here
          </button>
        )}
        {exists && anchorId !== null && (
          <>
            <button className="btn btn--primary btn--small" onClick={() => onOpen(anchorId)}>
              Open
            </button>
            <button className="btn btn--quiet btn--small" disabled={busy !== null} onClick={() => run('deeper', () => expandNode(anchorId, active.text))}>
              Go deeper anyway
            </button>
          </>
        )}
        {done && !exists && (
          <button className="btn btn--quiet btn--small" disabled={busy !== null} onClick={() => run('undo', () => undoPlacement(active.id))}>
            Undo
          </button>
        )}
        {places.length > 0 && status !== 'failed' && status !== 'cancelled' && status !== 'locating' && (
          <button className="btn btn--quiet btn--small" aria-expanded={showOthers} onClick={() => setShowOthers(s => !s)}>
            Other places
          </button>
        )}
        {(inFlight || status === 'awaiting_choice') && (
          <button className="btn btn--text-danger btn--small" disabled={busy !== null} onClick={() => run('cancel', () => cancelPlacement(active.id))}>
            Cancel
          </button>
        )}
      </footer>
    </section>
  )
}
