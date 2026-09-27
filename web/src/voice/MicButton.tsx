import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { errorMessage } from '../api'
import { transcribe } from './api'
import './mic.css'
import { useRecorder } from './useRecorder'

const NOTE_MS = 4000
/** Space between the mic and its note, as in mic.css. */
const NOTE_GAP = 8

export const MicIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
  </svg>
)

/**
 * The one dictation control: hold to talk (or tap for hands-free), and the transcript goes to onText for the owner
 * to put in its text box, where the learner can edit it. lessonId gives the transcriber that lesson's vocabulary.
 */
export function MicButton({ onText, lessonId, disabled }: { onText(text: string): void; lessonId?: string; disabled?: boolean }) {
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const recorder = useRecorder(async audio => {
    setBusy(true)
    try {
      const result = audio.size ? await transcribe(audio, lessonId) : null
      if (result?.speech && result.text) onText(result.text)
      else setNote('Nothing heard. Hold the mic while you speak.')
    } catch (e) {
      console.error('ed-u: transcription failed', e)
      setNote(`Transcription failed: ${errorMessage(e)}`)
    } finally {
      setBusy(false)
    }
  })
  const shown = recorder.error ?? note
  const micRef = useRef<HTMLButtonElement>(null)
  const noteRef = useRef<HTMLSpanElement>(null)
  const [noteBelow, setNoteBelow] = useState(false)

  // The note sits above the mic unless that would put it off the top of the window (the top bar's mic): then below.
  useLayoutEffect(() => {
    if (shown) setNoteBelow(micRef.current!.getBoundingClientRect().top < noteRef.current!.offsetHeight + NOTE_GAP)
  }, [shown])

  useEffect(() => {
    if (!note) return
    const t = setTimeout(() => setNote(null), NOTE_MS)
    return () => clearTimeout(t)
  }, [note])

  const label = recorder.listening
    ? recorder.handsFree
      ? 'Listening. Pause or tap to finish'
      : 'Listening. Let go to finish'
    : busy
      ? 'Transcribing'
      : 'Dictate: hold to talk, or tap for hands-free'
  return (
    <span className="mic-control">
      <button
        ref={micRef}
        type="button"
        className={`mic${recorder.listening ? ' is-rec' : ''}${busy ? ' is-busy' : ''}`}
        style={{ '--lvl': recorder.level } as CSSProperties}
        disabled={disabled || busy}
        aria-label={label}
        title={label}
        aria-pressed={recorder.listening}
        onPointerDown={e => {
          if (e.button !== 0) return
          e.preventDefault()
          e.currentTarget.setPointerCapture(e.pointerId)
          setNote(null)
          recorder.press()
        }}
        onPointerUp={recorder.release}
        onPointerCancel={recorder.release}
        onClick={e => {
          if (e.detail !== 0) return // pointer clicks are handled by press/release; this is Enter or Space
          setNote(null)
          recorder.press()
          recorder.release()
        }}
      >
        {busy ? <span className="mic__spinner" aria-hidden="true" /> : <MicIcon />}
      </button>
      {shown && (
        <span ref={noteRef} className={`mic-note${noteBelow ? ' is-below' : ''}`} role="status">
          {shown}
        </span>
      )}
    </span>
  )
}
