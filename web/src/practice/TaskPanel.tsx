import { useCallback, useEffect, useRef, useState, type ClipboardEvent, type DragEvent } from 'react'
import { ApiError, errorMessage, formatClock, onEvent, percent } from '../api'
import '../styles/drawer.css'
import { MicButton } from '../voice/MicButton'
import { InlineMarkdown, Markdown } from './Markdown'
import {
  practice,
  type Attempt,
  type NumberCheck,
  type PracticeSet,
  type SetItem,
  type TaskGrade,
  type TaskView,
  type Upload,
  type UploadKind,
} from './api'

const KIND_LABEL: Record<UploadKind, string> = {
  image: 'photos',
  pdf: 'PDFs',
  spreadsheet: '.xlsx spreadsheets',
  text: 'text, .docx or source files',
}
const KIND_ACCEPT: Record<UploadKind, string> = {
  image: 'image/*,.heic,.heif',
  pdf: '.pdf',
  spreadsheet: '.xlsx',
  text: '.txt,.md,.csv,.tsv,.json,.docx,.py,.js,.ts,.tsx,.java,.c,.cpp,.h,.go,.rs,.rb,.swift,.sql,.r,.m,.sh,.html,.css,.xml,.yaml,.toml,.tex',
}
/** The server's per-answer cap (edu.api.practice.MAX_FILES). */
const MAX_FILES = 8

type Pending = { key: number; name: string; error: string | null }

/** As edu.assignments.learner_solution shows values: a fraction as a percent, a multiple as "2.5x", a ratio bare. */
function formatValue(value: number, unit: string) {
  if (unit === 'fraction') return `${Number((value * 100).toPrecision(6))}%`
  const shown = Number(value.toPrecision(6)).toLocaleString('en-US', { maximumFractionDigits: 6 })
  if (unit === 'x') return `${shown}x`
  return unit && unit !== 'ratio' ? `${shown} ${unit}` : shown
}

function formatBytes(n: number) {
  return n < 1 << 20 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / (1 << 20)).toFixed(1)} MB`
}

function Elapsed({ since }: { since: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  return <span className="num">{formatClock((now - since) / 1000)}</span>
}

function ProvidedFile({ file }: { file: TaskView['provided_files'][number] }) {
  return (
    <details className="provided">
      <summary>
        <span className="provided__name">{file.filename}</span>
        <a
          className="link-btn"
          href={`data:${file.media_type};charset=utf-8,${encodeURIComponent(file.content)}`}
          download={file.filename}
          onClick={e => e.stopPropagation()}
        >
          Download
        </a>
      </summary>
      {file.media_type === 'text/markdown' ? <Markdown text={file.content} /> : <pre className="md__code">{file.content}</pre>}
    </details>
  )
}

function Feedback({ attempt, grade }: { attempt: Attempt; grade: TaskGrade }) {
  return (
    <section className={`feedback ${grade.passed ? 'is-pass' : 'is-fail'}`} aria-live="polite">
      <header className="feedback__head">
        <p className="feedback__verdict">{grade.passed ? 'Passed' : 'Not passed yet'}</p>
        <p className="feedback__score num">{percent(grade.score)}</p>
      </header>
      {attempt.meta.assisted && grade.passed && (
        <p className="feedback__note">
          Assisted: you opened the solution before this attempt, so it does not pass this rung.
        </p>
      )}
      {grade.addressed_to_grader && (
        <p className="feedback__flag" role="alert">
          Your submission contained text aimed at the grader. It was ignored; only the work itself was graded.
        </p>
      )}
      {grade.submission_notes.length > 0 && (
        <ul className="feedback__notes">
          {grade.submission_notes.map((n, i) => (
            <li key={i}>
              <Markdown text={n} />
            </li>
          ))}
        </ul>
      )}
      {grade.feedback && <Markdown className="feedback__text" text={grade.feedback} />}
      {grade.next_step && (
        <div className="feedback__next">
          <span>Next</span>
          <Markdown text={grade.next_step} />
        </div>
      )}
      {!grade.model_called && <p className="feedback__note">Checked by code: this task has only numeric answers.</p>}
    </section>
  )
}

function History({ attempts }: { attempts: Attempt[] }) {
  if (attempts.length < 2) return null
  return (
    <details className="history">
      <summary>Earlier attempts ({attempts.length - 1})</summary>
      <ol>
        {attempts.slice(0, -1).map((a, i) => (
          <li key={a.id}>
            <span>Attempt {i + 1}</span>
            <span className="num">{new Date(a.created_at * 1000).toLocaleString()}</span>
            <span>
              {a.status === 'graded'
                ? `${percent(a.score)}, ${a.passed ? (a.meta.assisted ? 'passed (assisted)' : 'passed') : 'not passed'}`
                : a.status === 'failed'
                  ? 'grading failed'
                  : 'grading'}
            </span>
          </li>
        ))}
      </ol>
    </details>
  )
}

function Task({ set, item, onChanged }: { set: PracticeSet; item: SetItem; onChanged(): void }) {
  const view = item.prompt as TaskView
  const latest = item.attempts.at(-1) ?? null
  const [numbers, setNumbers] = useState<Record<string, string>>(() => latest?.answer.numbers ?? {})
  const [text, setText] = useState(() => latest?.answer.text ?? '')
  const [via, setVia] = useState<'voice' | 'typed'>('typed')
  const [files, setFiles] = useState<Upload[]>(() => latest?.files ?? [])
  const [pending, setPending] = useState<Pending[]>([])
  const [dragging, setDragging] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [codeChecks, setCodeChecks] = useState<{ attemptId: number; numbers: NumberCheck[]; at: number } | null>(null)
  const [hintState, setHintState] = useState<'idle' | 'busy' | 'none'>('idle')
  const [hintError, setHintError] = useState<string | null>(null)
  const [confirmSolution, setConfirmSolution] = useState(false)
  const [solutionError, setSolutionError] = useState<string | null>(null)
  const picker = useRef<HTMLInputElement>(null)
  const nextKey = useRef(0)

  const kinds = [...new Set(view.uploads.flatMap(u => u.kinds))]
  const fileLimit = Math.min(MAX_FILES, view.uploads.reduce((n, u) => n + u.max_files, 0))
  const grading = latest?.status === 'grading'
  const graded = item.attempts.some(a => a.status === 'graded')
  const latestGrade = latest?.status === 'graded' ? (latest.grade as TaskGrade) : null
  // Before the grade arrives, the latest attempt's numbers are the ones code checked when it was submitted.
  const submitted = codeChecks !== null && latest !== null && codeChecks.attemptId === latest.id ? codeChecks : null
  const checks: NumberCheck[] = latestGrade?.numbers ?? submitted?.numbers ?? []
  const checkById = new Map(checks.map(c => [c.id, c]))

  const addFiles = (list: File[]) => {
    const room = fileLimit - files.length - pending.filter(p => p.error === null).length
    for (const file of list.slice(0, Math.max(0, room))) {
      const key = nextKey.current++
      setPending(p => [...p, { key, name: file.name, error: null }])
      practice.upload(file).then(
        u => {
          setPending(p => p.filter(x => x.key !== key))
          setFiles(f => [...f, u])
        },
        e => setPending(p => p.map(x => (x.key === key ? { ...x, error: errorMessage(e) } : x))),
      )
    }
    if (list.length > room) setSubmitError(`This task takes at most ${fileLimit} file${fileLimit === 1 ? '' : 's'}.`)
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragging(false)
    if (kinds.length) addFiles([...e.dataTransfer.files])
  }
  const onPaste = (e: ClipboardEvent) => {
    const pasted = [...e.clipboardData.files]
    if (pasted.length && kinds.length) {
      e.preventDefault()
      addFiles(pasted)
    }
  }

  const submit = async () => {
    setSubmitError(null)
    setSubmitting(true)
    try {
      const filled = Object.fromEntries(Object.entries(numbers).filter(([, v]) => v.trim()))
      const r = await practice.submitTask(item.id, { answer: { text, numbers: filled }, upload_ids: files.map(f => f.id), via })
      setCodeChecks({ attemptId: r.id, numbers: r.numbers, at: Date.now() })
      onChanged()
    } catch (e) {
      setSubmitError(errorMessage(e))
    } finally {
      setSubmitting(false)
    }
  }

  const hint = async () => {
    setHintState('busy')
    setHintError(null)
    try {
      await practice.hint(item.id)
      setHintState('idle')
      onChanged()
    } catch (e) {
      const none = e instanceof ApiError && e.status === 404
      setHintState(none ? 'none' : 'idle')
      if (!none) setHintError(errorMessage(e))
    }
  }

  const openSolution = async () => {
    setSolutionError(null)
    try {
      await practice.solution(item.id)
      setConfirmSolution(false)
      onChanged()
    } catch (e) {
      setSolutionError(errorMessage(e))
    }
  }

  return (
    <div className="task" onPaste={onPaste}>
      <Markdown className="task__text" text={view.task} />
      {view.why_it_matters && (
        <aside className="task__why">
          <h4>Why it matters</h4>
          <Markdown text={view.why_it_matters} />
        </aside>
      )}
      {view.materials.length > 0 && (
        <section className="task__section">
          <h4 className="task__h">You need</h4>
          <ul className="task__materials">
            {view.materials.map((m, i) => (
              <li key={i}>{m}</li>
            ))}
          </ul>
        </section>
      )}
      {view.data.length > 0 && (
        <section className="task__section">
          <h4 className="task__h">Data</h4>
          <table className="task__data">
            <tbody>
              {view.data.map(d => (
                <tr key={d.name}>
                  <th scope="row">{d.label}</th>
                  <td className="num">{formatValue(d.value, d.unit)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {view.provided_files.length > 0 && (
        <section className="task__section">
          <h4 className="task__h">Files for this task</h4>
          {view.provided_files.map(f => (
            <ProvidedFile key={f.filename} file={f} />
          ))}
        </section>
      )}

      <form
        className="answer"
        onSubmit={e => {
          e.preventDefault()
          submit()
        }}
      >
        <h3 className="answer__h">Your answer</h3>
        {view.numeric_fields.length > 0 && (
          <div className="answer__numbers">
            {view.numeric_fields.map(f => {
              const check = checkById.get(f.id)
              return (
                <label key={f.id} className={`num-field${check ? (check.ok ? ' is-ok' : ' is-wrong') : ''}`}>
                  <span className="num-field__label">{f.label}</span>
                  <span className="num-field__box">
                    <input
                      className="field num"
                      inputMode="decimal"
                      autoComplete="off"
                      value={numbers[f.id] ?? ''}
                      onChange={e => setNumbers(n => ({ ...n, [f.id]: e.target.value }))}
                      aria-describedby={check ? `check-${f.id}` : undefined}
                    />
                    {f.unit && f.unit !== 'fraction' && <span className="num-field__unit">{f.unit}</span>}
                  </span>
                  {check && (
                    <span id={`check-${f.id}`} className="num-field__check">
                      {check.ok ? 'Correct' : 'Not within tolerance'}
                      {check.expected !== undefined && <> · expected <span className="num">{formatValue(check.expected, f.unit)}</span></>}
                    </span>
                  )}
                </label>
              )
            })}
          </div>
        )}
        {view.text_prompt && (
          <div className="answer__text">
            <div className="answer__prompt">
              <Markdown text={view.text_prompt} />
              <span className="answer__req">{view.text_required ? 'Required' : 'Optional'}</span>
            </div>
            <div className="answer__box">
              <textarea
                className="field"
                rows={7}
                value={text}
                onChange={e => setText(e.target.value)}
                placeholder="Write or dictate your answer"
                aria-label="Written answer"
              />
              <MicButton
                disabled={submitting}
                onText={t => {
                  setVia('voice')
                  setText(prev => (prev.trim() ? `${prev.trimEnd()} ${t}` : t))
                }}
              />
            </div>
          </div>
        )}
        {kinds.length > 0 && (
          <div
            className={`drop${dragging ? ' is-dragging' : ''}`}
            onDragOver={e => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={e => {
              if (e.currentTarget.contains(e.relatedTarget as Node | null)) return
              setDragging(false)
            }}
            onDrop={onDrop}
          >
            <ul className="drop__slots">
              {view.uploads.map(u => (
                <li key={u.id}>
                  <Markdown text={u.label} />
                  <span className="answer__req">{u.required ? 'Required' : 'Optional'}</span>
                </li>
              ))}
            </ul>
            <p className="drop__hint">
              Drop, paste or{' '}
              <button type="button" className="link-btn" onClick={() => picker.current?.click()}>
                choose files
              </button>
              : {kinds.map(k => KIND_LABEL[k]).join(', ')}. Audio, video and 3D model files cannot be graded; send a photo
              or a PDF export instead.
            </p>
            <input
              ref={picker}
              type="file"
              hidden
              multiple
              accept={kinds.map(k => KIND_ACCEPT[k]).join(',')}
              onChange={e => {
                addFiles([...(e.target.files ?? [])])
                e.target.value = ''
              }}
            />
            {(files.length > 0 || pending.length > 0) && (
              <ul className="thumbs">
                {files.map(f => (
                  <li key={f.id} className="thumb">
                    {f.preview ? (
                      <img className="thumb__img" src={f.preview} alt={`Preview of ${f.name}`} />
                    ) : (
                      <span className="thumb__kind">{f.kind === 'spreadsheet' ? 'XLSX' : f.kind.toUpperCase()}</span>
                    )}
                    <span className="thumb__name" title={f.name}>
                      {f.name}
                    </span>
                    <span className="thumb__size num">{formatBytes(f.bytes)}</span>
                    {f.warnings.map((w, i) => (
                      <span key={i} className="thumb__warn">
                        {w}
                      </span>
                    ))}
                    <button type="button" className="icon-btn icon-btn--small thumb__remove" aria-label={`Remove ${f.name}`}
                      onClick={() => setFiles(fs => fs.filter(x => x.id !== f.id))}>
                      <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                        <path d="M1 1 9 9M9 1 1 9" />
                      </svg>
                    </button>
                  </li>
                ))}
                {pending.map(p => (
                  <li key={p.key} className={`thumb${p.error ? ' is-error' : ''}`}>
                    {p.error ? <span className="thumb__kind">!</span> : <span className="spinner" aria-label="Uploading" />}
                    <span className="thumb__name" title={p.name}>
                      {p.name}
                    </span>
                    {p.error && <span className="thumb__warn">{p.error}</span>}
                    {p.error && (
                      <button type="button" className="icon-btn icon-btn--small thumb__remove" aria-label={`Dismiss ${p.name}`}
                        onClick={() => setPending(ps => ps.filter(x => x.key !== p.key))}>
                        <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                          <path d="M1 1 9 9M9 1 1 9" />
                        </svg>
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        <div className="answer__actions">
          <button className="btn btn--primary" disabled={submitting || grading || pending.some(p => p.error === null)}>
            {submitting ? 'Sending' : grading ? 'Grading' : latest ? 'Submit again' : 'Submit for grading'}
          </button>
          {set.result?.passed && <span className="answer__passed">This rung is passed. Extra attempts are practice.</span>}
        </div>
        {submitError && (
          <p className="form-error" role="alert">
            {submitError}
          </p>
        )}
      </form>

      {grading && (
        <div className="grading-note" role="status">
          <p className="grading-note__status">
            <span className="shimmer">Grading</span>
            {submitted && <Elapsed since={submitted.at} />}
          </p>
          <p className="grading-note__detail">Against the task's criteria. Text takes about 15 s, photos about 30 s.</p>
        </div>
      )}
      {latest?.status === 'failed' && (
        <div className="error-box" role="alert">
          <p className="error-box__title">Grading failed</p>
          <p className="error-box__detail">{latest.error}</p>
        </div>
      )}
      {latest && latestGrade && <Feedback attempt={latest} grade={latestGrade} />}

      <section className="task__section helps">
        <h4 className="task__h">Stuck?</h4>
        {item.hints_shown.length > 0 && (
          <ol className="hints">
            {item.hints_shown.map((h, i) => (
              <li key={i}>
                <Markdown text={h} />
              </li>
            ))}
          </ol>
        )}
        <div className="helps__actions">
          <button className="btn btn--quiet btn--small" onClick={hint} disabled={hintState !== 'idle'}>
            {hintState === 'none' ? 'No more hints' : item.hints_shown.length ? 'Another hint' : 'Show a hint'}
          </button>
          {!item.reveal?.reference_solution && !confirmSolution && (
            <button
              className="btn btn--quiet btn--small"
              disabled={!graded}
              title={graded ? undefined : 'Opens after your first graded attempt'}
              onClick={() => setConfirmSolution(true)}
            >
              Show solution
            </button>
          )}
        </div>
        {!graded && !item.reveal && <p className="helps__muted">The solution opens after your first graded attempt.</p>}
        {confirmSolution && (
          <div className="confirm">
            <span>After you see the solution, later passes count as assisted and do not pass this rung.</span>
            <button className="btn btn--danger btn--small" onClick={openSolution}>
              Show it
            </button>
            <button className="btn btn--quiet btn--small" onClick={() => setConfirmSolution(false)}>
              Keep trying
            </button>
          </div>
        )}
        {hintError && <p className="form-error">{hintError}</p>}
        {solutionError && <p className="form-error">{solutionError}</p>}
        {item.reveal?.reference_solution && (
          <div className="solution">
            <h4 className="task__h">Reference solution</h4>
            <Markdown text={item.reveal.reference_solution} />
          </div>
        )}
      </section>
      <History attempts={item.attempts} />
    </div>
  )
}

/** The Apply (advanced) or Project (assignment) task of one practice set, over the right side of the canvas. */
export function TaskPanel({ setId, backLabel, onClose, onChanged }: { setId: string; backLabel: string; onClose(): void; onChanged(): void }) {
  const [set, setSet] = useState<PracticeSet | null>(null)
  const [error, setError] = useState<string | null>(null)
  const loadSeq = useRef(0)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const refresh = useCallback(() => {
    const seq = ++loadSeq.current
    practice.set(setId).then(
      s => {
        if (!mounted.current || seq !== loadSeq.current) return
        setSet(s)
        setError(null)
      },
      e => {
        if (!mounted.current || seq !== loadSeq.current) return
        setError(errorMessage(e))
      },
    )
  }, [setId])
  useEffect(refresh, [refresh])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      if (document.querySelector('[aria-modal="true"]')) return
      if ((e.target as HTMLElement).closest('input, textarea, select')) return
      onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])
  useEffect(
    () =>
      onEvent(e => {
        if ((e.type === 'attempt' && e.set_id === setId) || (e.type === 'connection' && e.open)) {
          refresh()
          if (e.type === 'attempt') onChanged()
        }
      }),
    [setId, refresh, onChanged],
  )

  const item = set?.items[0]
  const view = item?.prompt as TaskView | undefined
  return (
    <section className="task-sheet" aria-label={view?.title ?? 'Practice task'}>
      <header className="task-sheet__head">
        <button className="btn btn--quiet btn--small" onClick={onClose}>
          <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" className="back-arrow">
            <path d="M7 1 3 5l4 4" />
          </svg>
          {backLabel}
        </button>
        {view && (
          <>
            <p className="task-sheet__rung">
              {view.level === 'apply' ? 'Apply' : 'Project'} · about {view.estimated_minutes} min
              {set?.result?.passed && <span className="task-sheet__passed">Passed</span>}
            </p>
            <h2 className="task-sheet__title">
              <InlineMarkdown text={view.title} />
            </h2>
          </>
        )}
      </header>
      <div className="task-sheet__body">
        {error && <p className="form-error">{error}</p>}
        {set && item && <Task key={item.id} set={set} item={item} onChanged={refresh} />}
      </div>
    </section>
  )
}
