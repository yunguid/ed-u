import { useRef, useState, type FormEvent, type ReactNode } from 'react'
import { errorMessage } from './api'
import { MicButton } from './voice/MicButton'

export type Via = 'voice' | 'typed'

const EXAMPLES = ["I'm learning 3D printing, I have a Bambu printer", 'Wine', 'How capital gains are taxed', 'Jazz harmony']

/**
 * The add-a-topic box, typed or dictated: a transcript lands in the box for the learner to edit before sending.
 * Large (the empty library) shows the examples below it; the top-bar size opens a menu under it while it has focus,
 * with the examples (while empty) above `menu`.
 */
export function TopicForm({ onSubmit, large = false, menu }: { onSubmit(text: string, via: Via): Promise<void>; large?: boolean; menu?: ReactNode }) {
  const [text, setText] = useState('')
  const [via, setVia] = useState<Via>('typed')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const t = text.trim()
    if (!t) return
    setBusy(true)
    setError(null)
    try {
      await onSubmit(t, via)
      setText('')
      setVia('typed')
      setOpen(false)
      inputRef.current?.blur()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const examples = (
    <div className="topic-form__try">
      <span className="eyebrow">Try</span>
      {EXAMPLES.map(s => (
        <button
          key={s}
          type="button"
          className="chip"
          onClick={() => {
            setText(s)
            setVia('typed')
            inputRef.current?.focus()
          }}
        >
          {s}
        </button>
      ))}
    </div>
  )
  const errorLine = error && <p className="form-error">{error}</p>

  return (
    <form
      className={`topic-form${large ? ' topic-form--large' : ''}`}
      onSubmit={submit}
      onFocus={() => setOpen(true)}
      onBlur={e => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOpen(false)
      }}
      onKeyDown={e => {
        if (e.key === 'Escape') {
          setOpen(false)
          inputRef.current?.blur()
        }
      }}
    >
      <div className="topic-form__row">
        <input
          ref={inputRef}
          className="topic-form__input"
          value={text}
          onChange={e => setText(e.target.value)}
          placeholder={large ? 'A subject, a skill, a question, with anything about you that matters' : 'Add a topic to your library'}
          aria-label="Topic to add to your library"
          autoFocus={large}
        />
        <MicButton
          disabled={busy}
          onText={t => {
            setText(prev => (prev.trim() ? `${prev.trim()} ${t}` : t))
            setVia('voice')
            inputRef.current?.focus()
          }}
        />
        <button className="topic-form__send" disabled={!text.trim() || busy} aria-label={busy ? 'Adding' : 'Add'} title={busy ? 'Adding' : 'Add'}>
          {busy ? (
            <span className="spinner" aria-hidden="true" />
          ) : (
            <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
              <path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" />
            </svg>
          )}
        </button>
      </div>
      {large ? (
        <>
          {examples}
          {errorLine}
        </>
      ) : (
        (open || error) && (
          // mousedown would move focus out of the input and close the menu before a click lands
          <div
            className="composer__menu"
            onMouseDown={e => e.preventDefault()}
            onClick={e => {
              const item = (e.target as HTMLElement).closest<HTMLButtonElement>('.recent__item')
              if (item && !item.disabled) {
                setOpen(false)
                inputRef.current?.blur()
              }
            }}
          >
            {errorLine}
            {!text && examples}
            {menu}
          </div>
        )
      )}
    </form>
  )
}

/** A small tree drawn the way Manim's Create draws: trunk first, leaves last, cross-links dashed. */
function TreeSketch() {
  return (
    <svg className="sketch" width="240" height="150" viewBox="0 0 240 150" aria-hidden="true">
      <g className="sketch__edges">
        <path d="M60 118 C60 100 95 100 95 82" style={{ animationDelay: '0.35s' }} />
        <path d="M180 118 C180 100 170 100 170 82" style={{ animationDelay: '0.35s' }} />
        <path d="M95 68 C95 50 130 50 130 32" style={{ animationDelay: '0.95s' }} />
        <path className="sketch__cross" d="M66 116 C80 96 150 100 164 82" style={{ animationDelay: '0.6s' }} />
        <path className="sketch__cross" d="M170 68 C170 50 136 50 134 32" style={{ animationDelay: '1.15s' }} />
      </g>
      <g className="sketch__nodes">
        <circle className="glyph--learned" cx="60" cy="125" r="7" style={{ animationDelay: '0s' }} />
        <circle className="glyph--learned" cx="180" cy="125" r="7" style={{ animationDelay: '0.1s' }} />
        <g style={{ animationDelay: '0.75s' }}>
          <circle className="sketch__ring sketch__ring--teal" cx="95" cy="75" r="7" />
          <path className="sketch__half" d="M95 68 A7 7 0 0 1 95 82 Z" />
        </g>
        <circle className="sketch__ring sketch__ring--blue" cx="170" cy="75" r="7" style={{ animationDelay: '0.85s' }} />
        <circle className="sketch__ring sketch__ring--gray" cx="130" cy="25" r="7" style={{ animationDelay: '1.4s' }} />
      </g>
    </svg>
  )
}

/** Shown over the canvas while the library is empty and nothing is being placed. */
export function EmptyState({ onSubmit }: { onSubmit(text: string, via: Via): Promise<void> }) {
  return (
    <div className="empty empty--overlay">
      <TreeSketch />
      <h1 className="empty__title">What do you want to learn?</h1>
      <p className="empty__lede">
        Type or say a topic, with anything about you that matters. Claude finds where it belongs in your library and
        writes the branch; every topic can become an animated lesson with practice.
      </p>
      <TopicForm onSubmit={onSubmit} large />
      <figure className="empty__quote">
        <blockquote>
          “view knowledge as sort of a semantic tree — make sure you understand the fundamental principles, ie the
          trunk and big branches, before you get into the leaves/details or there is nothing for them to hang on to”
        </blockquote>
        <figcaption>Elon Musk, Reddit AMA, January 2015</figcaption>
      </figure>
    </div>
  )
}
