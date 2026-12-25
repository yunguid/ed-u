import { lazy, Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  api,
  errorMessage,
  LEARNING_STAGE_LABEL,
  lessonPhase,
  onEvent,
  stageLabel,
  type Focus,
  type Graph,
  type NodeDetail,
  type Stage,
  type Tier,
} from '../api'
import { expandNode } from '../placement/api'
import { practice } from '../practice/api'
import '../styles/drawer.css'
import { Timeline } from '../Timeline'
import { timed, type TimedLessonEvent } from '../timelineRows'

const TaskPanel = lazy(() => import('../practice/TaskPanel').then(m => ({ default: m.TaskPanel })))

const STAGES: Stage[] = ['new', 'started', 'learned', 'practiced', 'mastered']
const TIER_LABEL: Record<Tier, string> = { basics: 'Basics', intermediate: 'Intermediate', advanced: 'Advanced' }
type Rung = 'advanced' | 'assignment'
type Link = NodeDetail['links'][number]

function useAction() {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const run = async (name: string, fn: () => Promise<void>) => {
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
  return { busy, error, run }
}

function StageGlyph({ stage, size = 16 }: { stage: Stage; size?: number }) {
  const rank = STAGES.indexOf(stage)
  return (
    <svg className={`drawer-sglyph drawer-sglyph--${stage}`} width={size} height={size} viewBox="0 0 18 18" aria-hidden="true">
      {rank >= 3 && <circle className="drawer-sglyph__outer" cx="9" cy="9" r="7.8" />}
      <circle className="drawer-sglyph__ring" cx="9" cy="9" r="5" />
      {rank === 1 && <path className="drawer-sglyph__fill" d="M9 4a5 5 0 0 1 0 10Z" />}
      {rank >= 2 && <circle className="drawer-sglyph__fill" cx="9" cy="9" r="5" />}
    </svg>
  )
}

function Ladder({ stage }: { stage: Stage }) {
  const rank = STAGES.indexOf(stage)
  return (
    <ol className="ladder-stages" aria-label={`Stage: ${LEARNING_STAGE_LABEL[stage]}`}>
      {STAGES.slice(1).map((s, i) => (
        <li key={s} className={i + 1 <= rank ? 'is-reached' : ''} aria-current={i + 1 === rank ? 'step' : undefined}>
          <span className="ladder-stages__index">{String(i + 1).padStart(2, '0')}</span>
          {LEARNING_STAGE_LABEL[s]}
        </li>
      ))}
    </ol>
  )
}

function LessonBox({ node, onOpenLesson, onChanged }: { node: NodeDetail; onOpenLesson(id: string): void; onChanged(): void }) {
  const lesson = node.lesson
  const phase = lessonPhase(lesson)
  const [events, setEvents] = useState<TimedLessonEvent[]>([])
  const { busy, error, run } = useAction()
  const lessonId = lesson?.id
  useEffect(() => {
    if (!lessonId) return
    return onEvent(e => {
      if (e.type === 'lesson' && e.lesson_id === lessonId) setEvents(prev => [...prev, timed(e, Date.now())])
    })
  }, [lessonId])

  const start = (name: string) =>
    run(name, async () => {
      const started = await api.startLesson(node.id)
      if (started.job_id === null) onOpenLesson(started.lesson_id)
      onChanged()
    })
  const kindNote = node.children.length > 0 ? 'an overview of the topics inside' : 'a concept lesson'
  // Before a lesson exists: the tier store.create_lesson will give it (difficulty 1-2 basics, 3 intermediate, 4 advanced)
  const tier = TIER_LABEL[lesson?.tier ?? (node.difficulty >= 4 ? 'advanced' : node.difficulty === 3 ? 'intermediate' : 'basics')]
  return (
    <section className="drawer__section lesson-box">
      <h3 className="drawer__h">
        Lesson <span className="tier">{tier}</span>
        {lesson && <span className="lesson-kind">{lesson.kind === 'overview' ? 'Overview' : 'Concept'}</span>}
      </h3>
      {phase === 'none' && (
        <>
          <p className="drawer__muted">
            Claude plans {kindNote} at the {tier.toLowerCase()} level, Manim renders it and a narrator voices it. It takes
            about 15 minutes; you can keep exploring meanwhile.
          </p>
          <button className="btn btn--primary" onClick={() => start('start')} disabled={busy !== null}>
            {busy ? 'Starting' : 'Generate lesson'}
          </button>
        </>
      )}
      {phase === 'ready' && (
        <>
          <button className="btn btn--primary btn--watch" onClick={() => onOpenLesson(lesson!.id)}>
            <svg width="10" height="12" viewBox="0 0 10 12" aria-hidden="true">
              <path d="M0 0 10 6 0 12Z" fill="currentColor" />
            </svg>
            Watch lesson
          </button>
          {lesson!.gate_failed && (
            <div className="retake">
              <p className="drawer__muted">
                The quick checks and final answer count on your first try, so a retake builds a new lesson with fresh
                questions. It takes about 15 minutes.
              </p>
              <button className="btn btn--quiet" onClick={() => start('retake')} disabled={busy !== null}>
                {busy === 'retake' ? 'Starting retake' : 'Retake with new questions'}
              </button>
            </div>
          )}
        </>
      )}
      {phase === 'failed' && (
        <>
          <div className="error-box" role="alert">
            <p className="error-box__title">Generation stopped at {stageLabel(lesson!.stage).toLowerCase()}</p>
            {lesson!.error && <pre className="error-box__detail">{lesson!.error}</pre>}
          </div>
          <button className="btn btn--primary" onClick={() => start('resume')} disabled={busy !== null}>
            {busy ? 'Resuming' : 'Resume generation'}
          </button>
        </>
      )}
      {(phase === 'generating' || (phase === 'failed' && events.length > 0)) && <Timeline events={events} lesson={lesson!} />}
      {error && <p className="form-error">{error}</p>}
    </section>
  )
}

function Rungs({ node, onOpenSet, onChanged }: { node: NodeDetail; onOpenSet(id: string): void; onChanged(): void }) {
  // The practice job writing each rung's task, by job id; practice job events carry no rung until they are done.
  const [jobs, setJobs] = useState<Partial<Record<Rung, string>>>({})
  const [errors, setErrors] = useState<Partial<Record<Rung, string>>>({})
  useEffect(
    () =>
      onEvent(e => {
        if (e.type !== 'job' || e.kind !== 'practice' || (e.status !== 'done' && e.status !== 'error')) return
        const rung = (Object.keys(jobs) as Rung[]).find(r => jobs[r] === e.job_id)
        if (!rung) return
        setJobs(prev => ({ ...prev, [rung]: undefined }))
        if (e.status === 'error') setErrors(er => ({ ...er, [rung]: `Writing the task failed: ${e.message}` }))
        onChanged()
      }),
    [jobs, onChanged],
  )
  const request = async (rung: Rung) => {
    setErrors(er => ({ ...er, [rung]: undefined }))
    try {
      const { job_id } = await practice.request(node.id, rung)
      setJobs(prev => ({ ...prev, [rung]: job_id }))
    } catch (e) {
      setErrors(er => ({ ...er, [rung]: errorMessage(e) }))
    }
  }

  const latest = (rung: string) => node.practice_sets.find(s => s.rung === rung) ?? null
  const basics = node.lesson ? node.practice_sets.find(s => s.lesson_id === node.lesson!.id) ?? null : null
  const conceptReady = node.lessons.some(l => l.kind === 'concept' && l.status === 'ready')
  // a node's lesson kind is fixed when the lesson is created: an overview when the node has children (create_lesson)
  const overviewOnly = !conceptReady && (node.lesson ? node.lesson.kind === 'overview' : node.children.length > 0)

  const status = (set: ReturnType<typeof latest>) =>
    !set ? null : set.result === null ? 'Not passed yet' : set.result.passed ? 'Passed' : 'Not passed'
  const rows: { rung: Rung; name: string; what: string }[] = [
    { rung: 'advanced', name: 'Apply', what: 'A worked problem with real numbers or decisions, 15 to 30 minutes.' },
    { rung: 'assignment', name: 'Project', what: 'Do something real in your own context and submit it: photos, a PDF, a spreadsheet, text.' },
  ]
  return (
    <section className="drawer__section">
      <h3 className="drawer__h">Practice</h3>
      <Ladder stage={node.stage} />
      <ol className="rungs">
        <li className={`rung${basics?.result?.passed ? ' is-pass' : ''}`}>
          <div className="rung__head">
            <span className="rung__name">
              <span className="rung__index">01</span>Check and explain
            </span>
            <span className={`rung__status${basics?.result?.passed ? ' is-pass' : ''}`}>
              {status(basics) ?? (node.lesson ? 'In the lesson' : 'Comes with the lesson')}
            </span>
          </div>
          <p className="rung__what">Quick checks while you watch, then the lesson's final question.</p>
        </li>
        {rows.map(({ rung, name, what }, i) => {
          const set = latest(rung)
          const working = jobs[rung] !== undefined
          return (
            <li key={rung} className={`rung${set?.result?.passed ? ' is-pass' : ''}`}>
              <div className="rung__head">
                <span className="rung__name">
                  <span className="rung__index">{String(i + 2).padStart(2, '0')}</span>
                  {name}
                </span>
                <span className={`rung__status${set?.result?.passed ? ' is-pass' : ''}`}>{status(set) ?? ''}</span>
              </div>
              <p className="rung__what">{what}</p>
              {conceptReady ? (
                <div className="rung__actions">
                  {set && (
                    <button className="btn btn--primary btn--small" onClick={() => onOpenSet(set.id)}>
                      Open {name.toLowerCase()} task
                    </button>
                  )}
                  <button className="btn btn--quiet btn--small" disabled={working} onClick={() => request(rung)}>
                    {working && <span className="spinner" aria-hidden="true" />}
                    {working ? 'Writing the task' : set ? 'New task' : `Get ${rung === 'advanced' ? 'an' : 'a'} ${name.toLowerCase()} task`}
                  </button>
                </div>
              ) : (
                <p className="rung__locked">
                  {overviewOnly
                    ? 'Overview lessons stop at check and explain. Open a topic inside for Apply and Project.'
                    : 'Written from this topic’s lesson once it is ready.'}
                </p>
              )}
              {working && <p className="drawer__muted rung__note">Claude writes and checks the task; this takes a minute or two.</p>}
              {errors[rung] && <p className="form-error">{errors[rung]}</p>}
            </li>
          )
        })}
      </ol>
    </section>
  )
}

function NodeLinks({ title, links, nodeId, onGo }: { title: string; links: Link[]; nodeId: number; onGo(id: number): void }) {
  if (links.length === 0) return null
  return (
    <section className="drawer__section">
      <h3 className="drawer__h">
        {title} <span className="count">{links.length}</span>
      </h3>
      <ul className="node-list">
        {links.map(l => {
          const other = l.src_id === nodeId ? { id: l.dst_id, title: l.dst_title } : { id: l.src_id, title: l.src_title }
          return (
            <li key={l.id}>
              <button className="node-list__item node-list__item--link" onClick={() => onGo(other.id)}>
                <span className="node-list__title">{other.title}</span>
                {l.why && <span className="node-list__why">{l.why}</span>}
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function Expand({ node, onFocus, onChanged }: { node: NodeDetail; onFocus(f: Focus): void; onChanged(): void }) {
  const [angle, setAngle] = useState('')
  const [placementId, setPlacementId] = useState<number | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const { busy, error, run } = useAction()
  useEffect(() => {
    if (placementId === null) return
    return onEvent(e => {
      if (e.type !== 'placement' || e.placement_id !== placementId) return
      if (e.status === 'applied') {
        onFocus({ ids: [node.id, ...(e.node_ids ?? [])], pulse: false, seq: Date.now() })
        onChanged()
      }
      if (['applied', 'failed', 'cancelled', 'undone'].includes(e.status)) {
        setPlacementId(null)
        setMessage(e.status === 'applied' ? null : e.message || `The expand ${e.status}.`)
      }
    })
  }, [placementId, node.id, onFocus, onChanged])
  const submit = (e: FormEvent) => {
    e.preventDefault()
    run('expand', async () => {
      setMessage(null)
      const started = await expandNode(node.id, angle.trim())
      setPlacementId(started.placement_id)
      setAngle('')
    })
  }
  const working = busy !== null || placementId !== null
  return (
    <section className="drawer__section">
      <h3 className="drawer__h">Go deeper</h3>
      {node.expandable ? (
        <form className="link-form" onSubmit={submit}>
          <input
            className="field field--small"
            value={angle}
            onChange={e => setAngle(e.target.value)}
            placeholder="Angle, optional (e.g. for my Bambu printer)"
            aria-label="Angle for the new subtopics"
            disabled={working}
          />
          <button className="btn btn--quiet btn--small" disabled={working}>
            {working && <span className="spinner" aria-hidden="true" />}
            {working ? 'Adding subtopics' : 'Add subtopics'}
          </button>
        </form>
      ) : (
        <p className="drawer__muted">An earlier expand found nothing deeper to add here.</p>
      )}
      {working && <p className="drawer__muted drawer__hint">Claude is writing the next level; new stars spawn in about a minute.</p>}
      {(error || message) && <p className="form-error">{error ?? message}</p>}
    </section>
  )
}

/**
 * The panel for the selected node: where it sits, its lesson, the practice ladder, links, expand and delete.
 * `onTaskOpen` says when the wider Apply/Project task sheet replaces the panel (the galaxy keeps the node clear of
 * it); `onDeleted` runs after a delete, which no job event reports.
 */
export function NodePanel(p: {
  nodeId: number
  graph: Graph
  onSelect(id: number | null): void
  onFocus(f: Focus): void
  onOpenLesson(lessonId: string): void
  onTaskOpen(open: boolean): void
  onDeleted(): void
}) {
  const { nodeId, graph, onSelect, onFocus, onOpenLesson, onTaskOpen, onDeleted } = p
  const [node, setNode] = useState<NodeDetail | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [openSet, setOpenSet] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)
  const focusSeq = useRef(0)
  const loadSeq = useRef(0)
  const mounted = useRef(true)
  const del = useAction()
  const taskOpen = openSet !== null && node !== null
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  useEffect(() => {
    if (!taskOpen) return
    onTaskOpen(true)
    return () => onTaskOpen(false)
  }, [taskOpen, onTaskOpen])

  const load = useCallback(() => {
    const seq = ++loadSeq.current
    api.node(nodeId).then(
      n => {
        if (!mounted.current || seq !== loadSeq.current) return
        setNode(n)
        setLoadError(null)
      },
      e => {
        if (!mounted.current || seq !== loadSeq.current) return
        setLoadError(errorMessage(e))
      },
    )
  }, [nodeId])
  useEffect(load, [load, graph])

  const go = (id: number) => {
    onSelect(id)
    onFocus({ ids: [id], pulse: true, seq: ++focusSeq.current })
  }

  if (openSet !== null && node)
    return (
      <Suspense fallback={<div className="task-sheet task-sheet--loading" />}>
        <TaskPanel setId={openSet} backLabel={node.title} onClose={() => setOpenSet(null)} onChanged={load} />
      </Suspense>
    )

  const buildsOn = node?.links.filter(l => l.kind === 'builds_on' && l.src_id === nodeId) ?? []
  const builtOnBy = node?.links.filter(l => l.kind === 'builds_on' && l.dst_id === nodeId) ?? []
  const related = node?.links.filter(l => l.kind === 'related') ?? []
  const inside = node ? node.rollup.total - 1 : 0

  return (
    <aside className="drawer" aria-label={node?.title ?? 'Topic'}>
      <header className="drawer__head">
        <nav className="crumbs" aria-label="Where this topic sits">
          {node && node.path.length === 0 && <span className="crumbs__here">Subject</span>}
          {node?.path.map(a => (
            <button key={a.id} className="crumbs__item" onClick={() => go(a.id)}>
              {a.title}
            </button>
          ))}
        </nav>
        <button className="icon-btn" onClick={() => onSelect(null)} aria-label="Close panel">
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
            <path d="M2 2 12 12M12 2 2 12" />
          </svg>
        </button>
        <h2 className="drawer__title">{node?.title ?? graph.nodes.find(n => n.id === nodeId)?.title}</h2>
        {node && (
          <p className={`drawer__state drawer__state--${node.stage}`}>
            <StageGlyph stage={node.stage} size={17} />
            {LEARNING_STAGE_LABEL[node.stage]}
            {node.rollup.total > 1 && (
              <span className="drawer__rollup">
                · {node.rollup.learned} of {node.rollup.total} topics here learned
              </span>
            )}
          </p>
        )}
      </header>
      <div className="drawer__body">
        {loadError && <p className="form-error">{loadError}</p>}
        {node && (
          <>
            {node.summary && <p className="drawer__summary">{node.summary}</p>}
            {node.learner_context && (
              <p className="context-note">
                <span>Your context</span> {node.learner_context}
              </p>
            )}
            <LessonBox key={node.lesson?.id} node={node} onOpenLesson={onOpenLesson} onChanged={load} />
            <Rungs node={node} onOpenSet={setOpenSet} onChanged={load} />
            {node.children.length > 0 && (
              <section className="drawer__section">
                <h3 className="drawer__h">
                  Inside <span className="count">{node.children.length}</span>
                </h3>
                <ul className="node-list">
                  {node.children.map(c => (
                    <li key={c.id}>
                      <button className="node-list__item" onClick={() => go(c.id)}>
                        <StageGlyph stage={c.stage} />
                        <span className="node-list__title">{c.title}</span>
                        <span className="node-list__state">{LEARNING_STAGE_LABEL[c.stage]}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <NodeLinks title="Builds on" links={buildsOn} nodeId={nodeId} onGo={go} />
            <NodeLinks title="Built on by" links={builtOnBy} nodeId={nodeId} onGo={go} />
            <NodeLinks title="Related" links={related} nodeId={nodeId} onGo={go} />
            <Expand node={node} onFocus={onFocus} onChanged={load} />
            <footer className="drawer__foot">
              {confirming ? (
                <div className="confirm">
                  <span>
                    Delete {node.title}
                    {inside > 0 ? ` and the ${inside} topic${inside === 1 ? '' : 's'} inside it` : ''}? Lessons, practice and
                    results go with {inside > 0 ? 'them' : 'it'}.
                  </span>
                  <button
                    className="btn btn--danger btn--small"
                    disabled={del.busy !== null}
                    onClick={() =>
                      del.run('delete', async () => {
                        await api.deleteNode(node.id)
                        onSelect(null)
                        onDeleted()
                      })
                    }
                  >
                    {del.busy ? 'Deleting' : `Delete ${node.rollup.total} topic${node.rollup.total === 1 ? '' : 's'}`}
                  </button>
                  <button className="btn btn--quiet btn--small" onClick={() => setConfirming(false)}>
                    Keep
                  </button>
                </div>
              ) : (
                <button className="btn btn--text-danger" onClick={() => setConfirming(true)}>
                  Delete topic
                </button>
              )}
              {del.error && <p className="form-error">{del.error}</p>}
            </footer>
          </>
        )}
      </div>
    </aside>
  )
}
