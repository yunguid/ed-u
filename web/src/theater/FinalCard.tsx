import { useEffect, useState, type ReactNode } from 'react'
import { formatClock, percent, type Checkpoint, type FinalResult } from '../api'
import { TexText } from '../TexText'
import { MicButton } from '../voice/MicButton'
import { gateReasons, highlightRanges, verdictView } from './grade'

export type FinalState = {
  draft: string
  /** Part of the draft was dictated: the answer is sent with via "voice". */
  dictated: boolean
  submitted: string
  phase: 'draft' | 'grading' | 'result'
  startedAt: number
  result: FinalResult | null
  error: string | null
}

function highlightQuotes(text: string, quotes: string[]): ReactNode[] {
  const out: ReactNode[] = []
  let at = 0
  highlightRanges(text, quotes).forEach(([a, b], i) => {
    if (a > at) out.push(text.slice(at, a))
    out.push(<mark key={i}>{text.slice(a, b)}</mark>)
    at = b
  })
  if (at < text.length) out.push(text.slice(at))
  return out
}

function Grading({ startedAt, answer }: { startedAt: number; answer: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  return (
    <div className="grading" role="status">
      <svg className="grading__orbit" width="44" height="44" viewBox="0 0 44 44" aria-hidden="true">
        <circle cx="22" cy="22" r="18" />
      </svg>
      <div>
        <p className="grading__title">Grading your answer against the rubric</p>
        <p className="grading__sub">
          Each criterion is checked separately. This usually takes 30 to 60 seconds.{' '}
          <span className="num">{formatClock((now - startedAt) / 1000)}</span>
        </p>
      </div>
      <p className="grading__answer">{answer}</p>
    </div>
  )
}

function Result({ result, answer }: { result: FinalResult; answer: string }) {
  const quotes = result.verdicts.map(v => v.evidence_quote).filter(Boolean)
  const reasons = gateReasons(result)
  return (
    <div className="result">
      <div className={`result__gate ${result.gate.passed ? 'is-pass' : 'is-fail'}`}>
        <p className="result__gate-title">{result.gate.passed ? 'Lesson passed. This topic is now learned.' : 'Not passed yet'}</p>
        {!result.first_attempt && (
          <p className="result__practice">
            Practice answer. Only your first graded answer counts for this lesson, so this score does not change the
            result below.
          </p>
        )}
        <dl className="result__nums">
          <div>
            <dt>Final answer</dt>
            <dd>{percent(result.score)}</dd>
          </div>
          <div>
            <dt>Quick checks right on first try</dt>
            <dd>{percent(result.gate.mcq_accuracy)}</dd>
          </div>
        </dl>
        {reasons.length > 0 && (
          <div className="result__why">
            <ul className="result__reasons">
              {reasons.map((r, i) => (
                <li key={i}>
                  <TexText text={r} />
                </li>
              ))}
            </ul>
            <p className="result__next">
              From the topic panel you can retake this topic with a new lesson and new questions. Quick checks and the
              final answer count only on your first try.
            </p>
          </div>
        )}
      </div>
      <section className="result__section">
        <h3 className="result__h">Your answer</h3>
        <p className="result__answer">{highlightQuotes(answer, quotes)}</p>
      </section>
      <section className="result__section">
        <h3 className="result__h">Rubric</h3>
        <ul className="verdicts">
          {result.verdicts.map(v => {
            const view = verdictView(v)
            return (
              <li key={v.id} className={`verdict verdict--${view.tone}`}>
                <span className="verdict__badge">{view.label}</span>
                <div className="verdict__body">
                  <p className="verdict__title">
                    {v.kind === 'misconception' && <span className="verdict__kind">Misconception: </span>}
                    <TexText text={v.description} />
                  </p>
                  {view.note && <p className="verdict__note">{view.note}</p>}
                  {v.evidence_quote && v.counted && <blockquote className="verdict__quote">{v.evidence_quote}</blockquote>}
                  <p className="verdict__why">
                    <TexText text={v.rationale} />
                  </p>
                </div>
              </li>
            )
          })}
        </ul>
      </section>
      <section className="result__section">
        <h3 className="result__h">Feedback</h3>
        <p className="result__text">
          <TexText text={result.feedback} />
        </p>
      </section>
      <details className="result__ref">
        <summary>Reference answer</summary>
        <p className="result__text">
          <TexText text={result.reference_answer} />
        </p>
      </details>
    </div>
  )
}

export function FinalCard({
  question,
  lessonId,
  state,
  decided,
  unanswered,
  onAnswer,
  onDraft,
  onDictate,
  onSubmit,
  onWatchAgain,
  onDone,
}: {
  question: string
  lessonId: string
  state: FinalState
  /** The lesson's gate as decided in an earlier viewing (passed or not), or null while undecided. */
  decided: boolean | null
  unanswered: Checkpoint[]
  onAnswer: (checkpointId: string) => void
  onDraft: (text: string) => void
  /** A dictated transcript, appended to the draft. */
  onDictate: (text: string) => void
  onSubmit: () => void
  onWatchAgain: () => void
  onDone: () => void
}) {
  return (
    <div className="card final-card" role="dialog" aria-labelledby="final-q">
      <p className="card__kind eyebrow">Final question</p>
      <h2 className="card__q" id="final-q">
        <TexText text={question} />
      </h2>
      {state.phase === 'draft' && (
        <>
          {decided !== null && (
            <p className="pending-checks__lead">
              {decided
                ? 'You passed this lesson in an earlier viewing.'
                : 'This lesson was decided without a pass in an earlier viewing; the topic panel can start a new lesson.'}{' '}
              Answers from now on are practice: they are graded but do not change that.
            </p>
          )}
          {decided === null && unanswered.length > 0 && (
            <section className="pending-checks" aria-label="Unanswered quick checks">
              <p className="pending-checks__lead">
                {unanswered.length === 1 ? 'One quick check is' : `${unanswered.length} quick checks are`} unanswered in
                this viewing. A check you never answer counts as wrong when deciding whether you pass.
              </p>
              <ul className="pending-checks__list">
                {unanswered.map(c => (
                  <li key={c.id}>
                    <span className="pending-checks__q">
                      <TexText text={c.question} />
                    </span>
                    <button className="btn btn--quiet btn--small" onClick={() => onAnswer(c.id)}>
                      Answer now
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <div className="final-card__compose">
            <textarea
              className="field final-card__answer"
              value={state.draft}
              onChange={e => onDraft(e.target.value)}
              placeholder="Explain it in your own words, as if to a friend who missed the lesson. Or hold the mic and say it."
              rows={7}
              autoFocus
            />
            <MicButton lessonId={lessonId} onText={onDictate} />
          </div>
          {state.error && <p className="form-error">Grading failed: {state.error}</p>}
          <footer className="card__foot">
            <span className="card__hint">Claude grades this against a rubric written with the lesson.</span>
            <button className="btn btn--primary" disabled={!state.draft.trim()} onClick={onSubmit}>
              {state.error ? 'Try grading again' : 'Submit for grading'}
            </button>
          </footer>
        </>
      )}
      {state.phase === 'grading' && <Grading startedAt={state.startedAt} answer={state.submitted} />}
      {state.phase === 'result' && state.result && (
        <>
          <Result result={state.result} answer={state.submitted} />
          <footer className="card__foot">
            <button className="btn btn--quiet" onClick={onWatchAgain}>
              Watch again
            </button>
            <button className="btn btn--primary" onClick={onDone}>
              Back to the graph
            </button>
          </footer>
        </>
      )}
    </div>
  )
}
