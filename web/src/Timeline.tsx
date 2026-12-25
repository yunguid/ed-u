import { useEffect, useMemo, useState } from 'react'
import { formatElapsed, stageLabel, type LessonRef } from './api'
import { buildRows, rowStatus, type StepStatus, type TimedLessonEvent } from './timelineRows'

function StatusMark({ status }: { status: StepStatus }) {
  if (status === 'running') return <span className="spinner" aria-label="Running" />
  if (status === 'done')
    return (
      <svg className="mark mark--done" width="12" height="12" viewBox="0 0 12 12" aria-label="Done">
        <path d="M2 6.4 4.8 9 10 3" />
      </svg>
    )
  if (status === 'stopped')
    return (
      <svg className="mark mark--stopped" width="12" height="12" viewBox="0 0 12 12" aria-label="Stopped">
        <path d="M3 6h6" />
      </svg>
    )
  return (
    <svg className="mark mark--error" width="12" height="12" viewBox="0 0 12 12" aria-label="Failed">
      <path d="M3 3 9 9M9 3 3 9" />
    </svg>
  )
}

export function Timeline({ events, lesson }: { events: TimedLessonEvent[]; lesson: LessonRef }) {
  const rows = useMemo(() => buildRows(events, lesson.status), [events, lesson.status])
  const running = rows.some(r => rowStatus(r) === 'running')
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [running])

  if (rows.length === 0)
    return (
      <ol className="timeline">
        <li className="tl-row is-running">
          <div className="tl-row__head">
            <StatusMark status="running" />
            <span className="tl-row__label">{stageLabel(lesson.stage)}</span>
          </div>
          <p className="tl-row__msg">Steps appear here as the pipeline reports them.</p>
        </li>
      </ol>
    )

  return (
    <ol className="timeline">
      {rows.map(row => {
        const status = rowStatus(row)
        const last = row.steps.at(-1)!
        const start = row.steps[0].start
        const end = last.end ?? now
        return (
          <li key={row.key} className={`tl-row is-${status}`}>
            <div className="tl-row__head">
              <StatusMark status={status} />
              <span className="tl-row__label">{row.label}</span>
              <span className="tl-row__time">{formatElapsed(Math.max(0, end - start))}</span>
            </div>
            {row.scene && (
              <ol className="tl-steps">
                {row.steps.map((s, i) => (
                  <li key={i} className={`tl-step is-${s.status}`} title={s.message || undefined}>
                    {s.label}
                    {s.end !== null && <span className="tl-step__time">{formatElapsed(Math.max(0, s.end - s.start))}</span>}
                  </li>
                ))}
              </ol>
            )}
            {last.message && <p className={`tl-row__msg${status === 'error' ? ' is-error' : ''}`}>{last.message}</p>}
          </li>
        )
      })}
    </ol>
  )
}
