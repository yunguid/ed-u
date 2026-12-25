import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { formatClock } from '../api'
import { Markdown } from '../practice/Markdown'
import { MicIcon } from '../voice/MicButton'
import type { Ask } from './useAsk'

/** Waiting for the first word of the answer: the elapsed seconds appear after one. */
function Thinking({ since }: { since: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(t)
  }, [])
  const seconds = Math.max(0, Math.floor((now - since) / 1000))
  return (
    <div className="qa__thinking" role="status">
      <span className="shimmer">Thinking</span>
      {seconds >= 1 && (
        <span className="qa__timer num" aria-hidden="true">
          {seconds}s
        </span>
      )}
    </div>
  )
}

const SendIcon = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
    <path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" />
  </svg>
)

/** The Questions tab: this lesson's questions and the tutor's answers. */
export function AskThread({ ask }: { ask: Ask }) {
  const rootRef = useRef<HTMLDivElement>(null)
  const end = useRef<HTMLDivElement>(null)
  const stickToBottom = useRef(true)
  const last = ask.thread.at(-1)

  useEffect(() => {
    const scroller = rootRef.current?.parentElement
    if (!scroller) return
    const onScroll = () => {
      const gap = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight
      stickToBottom.current = gap <= 48
    }
    scroller.addEventListener('scroll', onScroll, { passive: true })
    return () => scroller.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => {
    if (stickToBottom.current) end.current?.scrollIntoView({ block: 'end' })
  }, [ask.thread.length, last?.answer, last?.status])

  return (
    <div ref={rootRef} className="qa-thread" aria-live="polite">
      {ask.historyError && <p className="form-error">Earlier questions could not be loaded: {ask.historyError}</p>}
      {ask.thread.length === 0 && (
        <p className="qa-thread__empty">
          Confused? Pause and ask out loud. The tutor sees the frame on screen, what the narrator just said, and your
          earlier questions in this lesson.
        </p>
      )}
      {ask.thread.map(q => (
        <div key={q.key} className="qa">
          <span className="qa__when num">
            {formatClock(q.t)} · you {q.via === 'voice' ? 'asked' : 'typed'}
          </span>
          <p className={`qa__q${q.status === 'unheard' || q.status === 'transcribing' ? ' is-pending' : ''}`}>
            {q.status === 'transcribing' ? '…' : q.status === 'unheard' ? '(nothing heard)' : q.question}
          </p>
          {q.status === 'unheard' && <p className="qa__note">I didn't catch that. Hold the mic a little longer, or type it.</p>}
          {q.status === 'thinking' && <Thinking since={q.startedAt} />}
          {q.answer && <Markdown className="qa__a" text={q.answer} />}
          {q.status === 'error' && <p className="form-error">{q.error}</p>}
          {q.status === 'done' && q.seeTime !== null && (
            <div className="qa__actions">
              <button className="chip" onClick={() => ask.replay(q.seeTime!)}>
                Replay {formatClock(q.seeTime)}
              </button>
            </div>
          )}
        </div>
      ))}
      <div ref={end} />
    </div>
  )
}

/** Continue, the tutor's mic and the typed box, below the rail's tabs. */
export function AskComposer({ ask, blocked }: { ask: Ask; blocked: boolean }) {
  const [text, setText] = useState('')
  const resumeRef = useRef<HTMLButtonElement>(null)
  const { recorder, phase, resumeFrom } = ask
  const busy = phase === 'transcribing' || phase === 'thinking'
  const offerContinue = resumeFrom !== null && !blocked
  // Continue takes the focus when it appears, so Space (and Enter) continue whatever had it before: CC, a chapter, the
  // empty question box. A follow-up the learner is already typing keeps it.
  useEffect(() => {
    const el = document.activeElement
    const typing = (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) && el.value !== ''
    if (offerContinue && !typing) resumeRef.current!.focus()
  }, [offerContinue])
  return (
    <div className="ask">
      {offerContinue && (
        <button ref={resumeRef} className="btn btn--primary ask__resume" onClick={ask.resume}>
          Continue from {formatClock(resumeFrom)}
        </button>
      )}
      {recorder.error && <p className="form-error">{recorder.error}</p>}
      <form
        className="ask__shell"
        onSubmit={e => {
          e.preventDefault()
          const q = text.trim()
          if (q && ask.askTyped(q)) setText('')
        }}
      >
        {recorder.listening ? (
          <p className="ask__listening" role="status">
            <span className="ask__meter" style={{ '--lvl': recorder.level } as CSSProperties} aria-hidden="true" />
            <span className="num">{formatClock(recorder.elapsedMs / 1000)}</span>
            {recorder.handsFree ? 'pause or tap to send' : 'let go to send'}
          </p>
        ) : (
          <textarea
            className="ask__input"
            value={text}
            onChange={e => setText(e.target.value)}
            onKeyDown={e => {
              if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
              e.preventDefault()
              e.currentTarget.form!.requestSubmit()
            }}
            placeholder="Or type a question"
            aria-label="Type a question"
            autoComplete="off"
            rows={1}
          />
        )}
        <span className="mic-control">
          <button
            type="button"
            className={`mic${recorder.listening ? ' is-rec' : ''}`}
            style={{ '--lvl': recorder.level } as CSSProperties}
            disabled={(blocked || busy) && !recorder.listening}
            aria-label={recorder.listening ? 'Listening; let go to ask' : 'Hold to ask a question'}
            aria-pressed={recorder.listening}
            onPointerDown={e => {
              if (e.button !== 0) return
              e.preventDefault()
              e.currentTarget.setPointerCapture(e.pointerId)
              ask.press()
            }}
            onPointerUp={ask.release}
            onPointerCancel={ask.release}
            onClick={e => {
              if (e.detail !== 0) return // pointer clicks are handled by press/release; this is Enter or Space
              ask.press()
              ask.release()
            }}
          >
            <MicIcon />
          </button>
        </span>
        <button
          type="submit"
          className="ask__send"
          disabled={recorder.listening || busy || !text.trim()}
          aria-label="Ask"
        >
          <SendIcon />
        </button>
      </form>
      <p className="ask__hint">
        Hold <kbd>Q</kbd> or the mic and speak, then let go. Tap it to talk hands-free.
      </p>
    </div>
  )
}
