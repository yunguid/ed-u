import { useEffect, useRef, useState } from 'react'
import { api, onEvent, stageLabel, type ActiveLesson } from './api'

/** The top bar's list of lessons being generated; a row selects its node. Hidden while nothing is generating. */
export function LessonQueue({ onSelect }: { onSelect: (nodeId: number) => void }) {
  const [rows, setRows] = useState<ActiveLesson[]>([])
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let active = true
    let timer = 0
    let seq = 0
    const load = async () => {
      const n = ++seq
      try {
        const next = await api.activeLessons()
        if (active && n === seq) setRows(next)
      } catch (e) {
        if (active) console.error('ed-u: could not load /api/lessons/active', e)
      }
    }
    void load()
    // Lesson events arrive in bursts (one per scene step), so a burst refetches once.
    const unsubscribe = onEvent(e => {
      if ((e.type === 'connection' && e.open) || (e.type === 'job' && e.kind === 'lesson') || e.type === 'lesson') {
        clearTimeout(timer)
        timer = window.setTimeout(load, 300)
      }
    })
    return () => {
      active = false
      clearTimeout(timer)
      unsubscribe()
    }
  }, [])

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  if (rows.length === 0) return null
  const running = rows.filter(r => r.status === 'running').length
  const queued = rows.length - running

  return (
    <div className="queue" ref={rootRef}>
      <button className={`job${running > 0 ? ' is-running' : ''}`} aria-expanded={open} onClick={() => setOpen(o => !o)}>
        <span className="job__label">
          {running > 0 ? `Making ${running} ${running === 1 ? 'video' : 'videos'}` : 'Videos waiting'}
        </span>
        {queued > 0 && <span className="job__msg">{queued} queued</span>}
      </button>
      {open && (
        <ol className="queue__list">
          {rows.map(r => (
            <li key={r.id}>
              <button
                className="queue__row"
                onClick={() => {
                  onSelect(r.node_id)
                  setOpen(false)
                }}
              >
                <span className="queue__title">{r.title}</span>
                <span className={`queue__stage${r.status === 'running' ? ' is-running' : ''}`}>
                  {r.status === 'running' ? stageLabel(r.stage) : 'Queued'}
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
