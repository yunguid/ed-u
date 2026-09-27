import { useEffect, useState } from 'react'
import { errorMessage, type Checkpoint, type CheckpointResult } from '../api'
import { TexText } from '../TexText'

function verdictLine(kind: Checkpoint['kind'], correct: boolean) {
  if (kind === 'prediction') return correct ? 'Good prediction.' : 'Not quite. Keep watching to see why.'
  return correct ? 'Correct.' : 'Not quite.'
}

export function CheckpointCard({
  checkpoint,
  rewatchTitle,
  onSubmit,
  onContinue,
  onRewatch,
}: {
  checkpoint: Checkpoint
  rewatchTitle: string
  onSubmit: (choice: number) => Promise<CheckpointResult>
  onContinue: () => void
  onRewatch: () => void
}) {
  const [choice, setChoice] = useState<number | null>(null)
  const [result, setResult] = useState<CheckpointResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const headingId = `cp-${checkpoint.id}-q`
  const open = result === null && !busy
  const count = checkpoint.options.length

  // The number keys pick an option while the card is open; typing in a text field (the tutor's box) keeps its digits.
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).closest('input, textarea, select')) return
      const n = Number(e.key)
      if (!Number.isInteger(n) || n < 1 || n > count) return
      e.preventDefault()
      setChoice(n - 1)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, count])

  const submit = async () => {
    if (choice === null) return
    setBusy(true)
    setError(null)
    try {
      setResult(await onSubmit(choice))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={`card cp-card cp-card--${checkpoint.kind}`} role="dialog" aria-labelledby={headingId}>
      <p className="card__kind eyebrow">{checkpoint.kind === 'prediction' ? 'Make a prediction (not scored)' : 'Quick check'}</p>
      <h2 className="card__q" id={headingId}>
        <TexText text={checkpoint.question} />
      </h2>
      <div className="cp-options" role="radiogroup" aria-labelledby={headingId}>
        {checkpoint.options.map((opt, i) => {
          let cls = 'cp-opt'
          if (result) cls += i === result.correct_choice ? ' is-correct' : i === choice ? ' is-wrong' : ' is-other'
          else if (i === choice) cls += ' is-chosen'
          return (
            <button
              key={i}
              role="radio"
              aria-checked={choice === i}
              aria-keyshortcuts={String(i + 1)}
              className={cls}
              disabled={!open}
              onClick={() => setChoice(i)}
            >
              <span className="cp-opt__key num" aria-hidden="true">
                {i + 1}
              </span>
              <span className="cp-opt__text">
                <TexText text={opt} />
                {result && (
                  <span className="cp-opt__feedback">
                    {i === result.correct_choice && <strong>Correct answer. </strong>}
                    {i === choice && i !== result.correct_choice && <strong>Your answer. </strong>}
                    <TexText text={result.feedback[i]} />
                  </span>
                )}
              </span>
            </button>
          )
        })}
      </div>
      <footer className="card__foot">
        {result ? (
          <>
            <p className={`card__verdict ${result.correct ? 'is-correct' : 'is-wrong'}`} role="status">
              {verdictLine(checkpoint.kind, result.correct)}
            </p>
            <div className="card__actions">
              {!result.correct && (
                <button className="btn btn--quiet" onClick={onRewatch}>
                  Rewatch {rewatchTitle}
                </button>
              )}
              <button className="btn btn--primary" onClick={onContinue} autoFocus>
                Continue
              </button>
            </div>
          </>
        ) : (
          <>
            {error && <p className="form-error">Could not submit: {error}</p>}
            <button className="btn btn--primary" disabled={choice === null || busy} onClick={submit}>
              {busy ? 'Checking' : checkpoint.kind === 'prediction' ? 'Lock in prediction' : 'Submit answer'}
            </button>
          </>
        )}
      </footer>
    </div>
  )
}
