import { useRef, useState, type PointerEvent } from 'react'
import { formatClock, type Checkpoint, type Scene } from '../api'

export type MarkerState = 'open' | 'correct' | 'wrong'

/** Seek bar with chapter ticks and checkpoint markers. Dragging previews; `onSeek` fires on release with the pre-drag time. */
export function Scrubber({
  time,
  duration,
  scenes,
  checkpoints,
  markerState,
  onPreview,
  onSeek,
}: {
  time: number
  duration: number
  scenes: Scene[]
  checkpoints: Checkpoint[]
  markerState: (id: string) => MarkerState
  onPreview: (t: number) => void
  onSeek: (t: number, from: number) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const dragFrom = useRef<number | null>(null)
  const [hover, setHover] = useState<number | null>(null)
  const pct = (t: number) => `${(duration > 0 ? Math.min(Math.max(t / duration, 0), 1) * 100 : 0).toFixed(3)}%`

  const timeAt = (e: PointerEvent) => {
    const box = ref.current!.getBoundingClientRect()
    if (box.width <= 0 || duration <= 0) return 0
    return Math.min(Math.max((e.clientX - box.left) / box.width, 0), 1) * duration
  }

  const hoverScene = hover === null ? null : scenes.findLast(s => hover >= s.start) ?? scenes[0]

  return (
    <div
      ref={ref}
      className="scrub"
      role="slider"
      tabIndex={0}
      aria-label="Seek"
      aria-valuemin={0}
      aria-valuemax={Math.round(Math.max(0, duration))}
      aria-valuenow={Math.round(Math.max(0, time))}
      aria-valuetext={`${formatClock(time)} of ${formatClock(duration)}`}
      onKeyDown={e => {
        if (duration <= 0) return
        let next: number | null = null
        if (e.key === 'ArrowLeft') next = time - 5
        else if (e.key === 'ArrowRight') next = time + 5
        else if (e.key === 'PageDown') next = time - 30
        else if (e.key === 'PageUp') next = time + 30
        else if (e.key === 'Home') next = 0
        else if (e.key === 'End') next = duration
        if (next === null) return
        e.preventDefault()
        onSeek(Math.min(Math.max(next, 0), duration), time)
      }}
      onPointerDown={e => {
        ref.current!.setPointerCapture(e.pointerId)
        dragFrom.current = time
        onPreview(timeAt(e))
      }}
      onPointerMove={e => {
        const t = timeAt(e)
        setHover(t)
        if (dragFrom.current !== null) onPreview(t)
      }}
      onPointerUp={e => {
        if (dragFrom.current === null) return
        onSeek(timeAt(e), dragFrom.current)
        dragFrom.current = null
      }}
      onPointerCancel={() => {
        dragFrom.current = null
      }}
      onPointerLeave={() => setHover(null)}
    >
      <div className="scrub__rail">
        <div className="scrub__fill" style={{ width: pct(time) }} />
      </div>
      {scenes.slice(1).map(s => (
        <span key={s.id} className="scrub__tick" style={{ left: pct(s.start) }} />
      ))}
      {checkpoints.map(c => (
        <span
          key={c.id}
          className={`scrub__cp scrub__cp--${markerState(c.id)}${c.kind === 'prediction' ? ' scrub__cp--prediction' : ''}`}
          style={{ left: pct(c.time) }}
        />
      ))}
      <span className="scrub__thumb" style={{ left: pct(time) }} />
      {hover !== null && hoverScene && (
        <div className="scrub__tip" style={{ left: `clamp(6%, ${pct(hover)}, 94%)` }}>
          <span className="scrub__tip-time">{formatClock(hover)}</span>
          {hoverScene.title}
        </div>
      )}
    </div>
  )
}
