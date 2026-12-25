import { useEffect, useMemo, useRef, useState } from 'react'
import {
  api,
  errorMessage,
  formatClock,
  type Checkpoint,
  type CheckpointResult,
  type LessonId,
  type LessonInfo,
  type Manifest,
} from '../api'
import '../styles/theater.css'
import { AskComposer, AskThread } from './AskPanel'
import { CheckpointCard } from './CheckpointCard'
import { practice } from '../practice/api'
import { checkpointScene, earlierAnswers, restTime, skippedCheck, unansweredChecks, type Earlier } from './checkpoints'
import { FinalCard, type FinalState } from './FinalCard'
import { Scrubber, type MarkerState } from './Scrubber'
import { useAsk } from './useAsk'

const RATES = [1, 1.25, 1.5]
const CUE_LEAD = 0.5
/** A cue that ends at the media's end never fires `exit` (measured in Chrome 153), so `ended` shows checkpoints this close to it. */
const END_SLACK = 0.1
/** A cue exit shows its checkpoint only when playback reached this close to its time; a seek out of the cue lands elsewhere. */
const REACHED_SLACK = 0.05
const INITIAL_FINAL: FinalState = {
  draft: '',
  dictated: false,
  submitted: '',
  phase: 'draft',
  startedAt: 0,
  result: null,
  error: null,
}

function play(video: HTMLVideoElement) {
  video.play().catch(err => console.error('ed-u: the browser refused to start playback; press play', err))
}

const PlayIcon = () => (
  <svg width="14" height="16" viewBox="0 0 14 16" aria-hidden="true">
    <path d="M1 1 13 8 1 15Z" fill="currentColor" />
  </svg>
)
const PauseIcon = () => (
  <svg width="14" height="16" viewBox="0 0 14 16" aria-hidden="true">
    <path d="M2 1h3.5v14H2zM8.5 1H12v14H8.5z" fill="currentColor" />
  </svg>
)
const FullscreenIcon = ({ on }: { on: boolean }) => (
  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" className="ctl__stroke">
    {on ? <path d="M6 1v5H1M10 1v5h5M6 15v-5H1M10 15v-5h5" /> : <path d="M1 6V1h5M15 6V1h-5M1 10v5h5M15 10v5h-5" />}
  </svg>
)

/** `earlier`: checkpoints answered in earlier viewings count as answered (no pause, shown in the rail), as the gate
 * and the tutor count them. */
function Player({ lessonId, manifest, earlier, onClose }: { lessonId: LessonId; manifest: Manifest; earlier: Earlier; onClose: () => void }) {
  const { scenes, checkpoints } = manifest
  const rootRef = useRef<HTMLDivElement>(null)
  const videoRef = useRef<HTMLVideoElement>(null)
  const captionRef = useRef<HTMLTrackElement>(null)
  const cuesRef = useRef(new Map<string, VTTCue>())
  const armedRef = useRef(new Set<string>())
  const rewatchedRef = useRef(new Set<string>())
  const fireCount = useRef(0)
  const activeIdRef = useRef<string | null>(null)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(manifest.duration)
  const [rate, setRate] = useState(1)
  const [captionsOn, setCaptionsOn] = useState(true)
  const [caption, setCaption] = useState('')
  const [active, setActive] = useState<{ id: string; n: number } | null>(null)
  const [results, setResults] = useState<Record<string, CheckpointResult>>(earlier.results)
  const [finalOpen, setFinalOpen] = useState(false)
  const [final, setFinal] = useState<FinalState>(INITIAL_FINAL)
  const [fullscreen, setFullscreen] = useState(false)
  const [videoError, setVideoError] = useState<string | null>(null)
  const [tab, setTab] = useState<'chapters' | 'questions'>('chapters')

  const sceneById = useMemo(() => new Map(scenes.map(s => [s.id, s])), [scenes])
  const sceneAt = (t: number) => scenes.findLast(s => t >= s.start - 0.001) ?? scenes[0]
  const current = sceneAt(time)
  const activeCheckpoint = active ? checkpoints.find(c => c.id === active.id) : undefined
  const blocked = Boolean(active) || finalOpen
  const answered = new Set(Object.keys(results))

  /** Where Continue resumes after a question asked at t: the start of the caption sentence playing at t. */
  const resumePoint = (t: number) => {
    const cues = Array.from(captionRef.current?.track.cues ?? []) as VTTCue[]
    return cues.findLast(c => c.startTime <= t + 0.001)?.startTime ?? t
  }

  const showCheckpoint = (id: string | null) => {
    if (id !== null && activeIdRef.current === id) return
    activeIdRef.current = id
    if (id === null) return setActive(null)
    fireCount.current += 1
    setActive({ id, n: fireCount.current })
  }
  const showCheckpointRef = useRef(showCheckpoint)
  useEffect(() => {
    showCheckpointRef.current = showCheckpoint
  })

  useEffect(() => {
    const video = videoRef.current!
    const track = video.addTextTrack('metadata', 'checkpoints')
    track.mode = 'hidden'
    const cues = new Map<string, VTTCue>()
    for (const c of checkpoints) {
      const cue = new VTTCue(Math.max(0, c.time - CUE_LEAD), c.time, c.id)
      cue.pauseOnExit = !earlier.results[c.id]
      cue.onexit = () => {
        if (armedRef.current.has(c.id) && video.paused && video.currentTime >= c.time - REACHED_SLACK) {
          video.currentTime = restTime(c)
          setTime(video.currentTime)
          showCheckpointRef.current(c.id)
        }
      }
      track.addCue(cue)
      cues.set(c.id, cue)
    }
    cuesRef.current = cues
    armedRef.current = new Set(checkpoints.filter(c => !earlier.results[c.id]).map(c => c.id))
    return () => {
      for (const cue of cues.values()) track.removeCue(cue)
      track.mode = 'disabled'
    }
  }, [checkpoints, earlier])

  useEffect(() => {
    const el = captionRef.current!
    const track = el.track
    track.mode = 'hidden'
    const onChange = () => setCaption(Array.from(track.activeCues ?? [], c => (c as VTTCue).text).join('\n'))
    const onError = () => console.error(`ed-u: captions failed to load from ${manifest.captions}`)
    track.addEventListener('cuechange', onChange)
    el.addEventListener('error', onError)
    return () => {
      track.removeEventListener('cuechange', onChange)
      el.removeEventListener('error', onError)
    }
  }, [manifest.captions])

  useEffect(() => {
    if (!playing) return
    let raf = requestAnimationFrame(function tick() {
      setTime(videoRef.current!.currentTime)
      raf = requestAnimationFrame(tick)
    })
    return () => cancelAnimationFrame(raf)
  }, [playing])

  // A modal takes the focus, so Space and Enter no longer act on the button that opened it (left behind the theater).
  useEffect(() => rootRef.current!.focus(), [])

  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement === rootRef.current)
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])

  /** A backward seek across a checkpoint's rewatch-scene start counts as rewatching: it re-arms the checkpoint and flags the answer. */
  const rearmCrossed = (from: number, to: number) => {
    for (const c of checkpoints) {
      const start = sceneById.get(c.rewatch_scene)?.start ?? 0
      if (to <= start + 0.05 && from > start && c.time >= to) {
        rewatchedRef.current.add(c.id)
        armedRef.current.add(c.id)
        const cue = cuesRef.current.get(c.id)
        if (cue) cue.pauseOnExit = true
      }
    }
  }

  /** Moves the playhead; a forward seek past an unanswered check pauses on that check. Returns whether it did. */
  const seek = (t: number, from: number) => {
    const v = videoRef.current!
    const end = v.duration || duration
    const to = Math.min(Math.max(t, 0), end)
    v.currentTime = to
    setTime(to)
    if (to < from) rearmCrossed(from, to)
    const skipped = to > from ? skippedCheck(checkpoints, answered, to) : undefined
    if (skipped) v.pause()
    showCheckpoint(skipped?.id ?? null)
    if (to < end - 0.05) setFinalOpen(false)
    return Boolean(skipped)
  }

  const togglePlay = () => {
    const v = videoRef.current!
    if (blocked) return
    if (v.paused) play(v)
    else v.pause()
  }

  const ask = useAsk({
    lessonId,
    video: () => videoRef.current,
    blocked,
    resumePoint,
    onResume: t => {
      const v = videoRef.current!
      if (!seek(t, v.currentTime)) play(v)
    },
    onOpen: () => {
      setTab('questions')
      if (document.fullscreenElement) document.exitFullscreen()
    },
  })
  /** A question paused the lesson: the frame stays clear of the play button until Continue. */
  const askPaused = ask.phase !== 'idle' || ask.resumeFrom !== null

  const answer = async (c: Checkpoint, choice: number) => {
    const r = await api.answerCheckpoint(lessonId, c.id, choice, rewatchedRef.current.has(c.id))
    armedRef.current.delete(c.id)
    const cue = cuesRef.current.get(c.id)
    if (cue) cue.pauseOnExit = false
    setResults(m => ({ ...m, [c.id]: r }))
    return r
  }

  const openFinal = () => {
    videoRef.current!.pause()
    showCheckpoint(null)
    setFinalOpen(true)
  }

  const submitFinal = async () => {
    const text = final.draft.trim()
    setFinal(f => ({ ...f, phase: 'grading', submitted: text, startedAt: Date.now(), error: null }))
    try {
      const result = await api.submitFinal(lessonId, text, final.dictated ? 'voice' : 'typed')
      setFinal(f => ({ ...f, phase: 'result', result }))
    } catch (e) {
      console.error('ed-u: grading failed', e)
      setFinal(f => ({ ...f, phase: 'draft', error: errorMessage(e) }))
    }
  }

  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen()
    else rootRef.current!.requestFullscreen().catch(err => console.error('ed-u: full screen was refused', err))
  }

  const markerState = (id: string): MarkerState => (results[id] ? (results[id].correct ? 'correct' : 'wrong') : 'open')

  const onKey = useRef<(e: KeyboardEvent) => void>(() => {})
  useEffect(() => {
    onKey.current = e => {
      const target = e.target as HTMLElement
      if (target.closest('input, textarea, select')) return
      if (e.key === 'Escape') {
        if (!document.fullscreenElement && final.phase !== 'grading') onClose()
        return
      }
      if ((e.key === 'q' || e.key === 'Q') && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault()
        if (!e.repeat) ask.press()
        return
      }
      if (blocked) return
      const v = videoRef.current!
      if (e.key === ' ' && !target.closest('button, summary, a')) {
        e.preventDefault()
        if (ask.resumeFrom !== null) ask.resume()
        else togglePlay()
      } else if (e.key === 'ArrowLeft' && !target.closest('[role="slider"]')) {
        e.preventDefault()
        seek(v.currentTime - 5, v.currentTime)
      } else if (e.key === 'ArrowRight' && !target.closest('[role="slider"]')) {
        e.preventDefault()
        seek(v.currentTime + 5, v.currentTime)
      }
    }
  })
  useEffect(() => {
    const handler = (e: KeyboardEvent) => onKey.current(e)
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [])
  const release = useRef(ask.release)
  useEffect(() => {
    release.current = ask.release
  })
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'q' || e.key === 'Q') release.current()
    }
    document.addEventListener('keyup', handler)
    return () => document.removeEventListener('keyup', handler)
  }, [])

  return (
    <div
      ref={rootRef}
      className={`theater${fullscreen ? ' is-fullscreen' : ''}`}
      role="dialog"
      aria-modal="true"
      aria-label={manifest.title}
      tabIndex={-1}
    >
      <div className="theater__main">
        <div className={`stage${activeCheckpoint ? ' is-asking' : blocked ? ' is-dimmed' : ''}`}>
          <video
            ref={videoRef}
            className="stage__video"
            src={manifest.video}
            preload="auto"
            playsInline
            onClick={togglePlay}
            onPlay={() => {
              setPlaying(true)
              ask.played()
            }}
            onPause={e => {
              setPlaying(false)
              setTime(e.currentTarget.currentTime)
            }}
            onEnded={e => {
              const end = e.currentTarget.duration
              const pending = checkpoints.find(c => armedRef.current.has(c.id) && c.time >= end - END_SLACK)
              if (pending) showCheckpoint(pending.id)
              setFinalOpen(true)
            }}
            onLoadedMetadata={e => {
              setDuration(e.currentTarget.duration)
              play(e.currentTarget)
            }}
            onRateChange={e => setRate(e.currentTarget.playbackRate)}
            onError={() => {
              const msg = `The lesson video could not be loaded from ${manifest.video}.`
              console.error(`ed-u: ${msg}`, videoRef.current?.error)
              setVideoError(msg)
            }}
          >
            <track ref={captionRef} kind="captions" src={manifest.captions} srcLang="en" label="English" />
          </video>
          {!playing && !blocked && !videoError && !askPaused && (
            <button className="stage__play" onClick={togglePlay} aria-label="Play">
              <PlayIcon />
            </button>
          )}
          {videoError && <p className="stage__error">{videoError}</p>}
          {askPaused && !blocked && (
            <span className={`stage__pill${ask.phase === 'listening' ? ' is-rec' : ''}`} role="status">
              {ask.phase === 'listening' ? 'Listening' : 'Paused for your question'}
            </span>
          )}
          {activeCheckpoint && active && (
            <div className="stage__overlay">
              <CheckpointCard
                key={`${active.id}:${active.n}`}
                checkpoint={activeCheckpoint}
                rewatchTitle={sceneById.get(activeCheckpoint.rewatch_scene)?.title ?? 'the scene'}
                onSubmit={choice => answer(activeCheckpoint, choice)}
                onContinue={() => {
                  const v = videoRef.current!
                  if (finalOpen) return showCheckpoint(null)
                  const next = skippedCheck(checkpoints, answered, v.currentTime)
                  if (next) return showCheckpoint(next.id)
                  showCheckpoint(null)
                  if (v.ended) setFinalOpen(true)
                  else play(v)
                }}
                onRewatch={() => {
                  const v = videoRef.current!
                  if (!seek(sceneById.get(activeCheckpoint.rewatch_scene)?.start ?? 0, v.currentTime)) play(v)
                }}
              />
            </div>
          )}
          {finalOpen && !activeCheckpoint && (
            <div className="stage__overlay">
              <FinalCard
                question={manifest.final_question.question}
                lessonId={lessonId}
                state={final}
                decided={earlier.passed}
                unanswered={unansweredChecks(checkpoints, answered)}
                onAnswer={showCheckpoint}
                onDraft={draft => setFinal(f => ({ ...f, draft }))}
                onDictate={text =>
                  setFinal(f => ({ ...f, draft: f.draft.trimEnd() ? `${f.draft.trimEnd()} ${text}` : text, dictated: true }))
                }
                onSubmit={submitFinal}
                onWatchAgain={() => {
                  const v = videoRef.current!
                  setFinal(INITIAL_FINAL)
                  setFinalOpen(false)
                  seek(0, v.currentTime)
                  play(v)
                }}
                onDone={onClose}
              />
            </div>
          )}
        </div>
        <div className="captions">{captionsOn && caption && !finalOpen && <p className="captions__text">{caption}</p>}</div>
        <div className="controls">
          <button className="ctl" onClick={togglePlay} disabled={blocked} aria-label={playing ? 'Pause' : 'Play'}>
            {playing ? <PauseIcon /> : <PlayIcon />}
          </button>
          <span className="controls__time num">
            {formatClock(time)}
            <span className="controls__dur"> / {formatClock(duration)}</span>
          </span>
          <Scrubber
            time={time}
            duration={duration}
            scenes={scenes}
            checkpoints={checkpoints}
            markerState={markerState}
            onPreview={t => {
              videoRef.current!.currentTime = t
              setTime(t)
            }}
            onSeek={seek}
          />
          <div className="rates" role="group" aria-label="Playback speed">
            {RATES.map(r => (
              <button
                key={r}
                className={`rates__btn num${r === rate ? ' is-on' : ''}`}
                aria-pressed={r === rate}
                onClick={() => {
                  videoRef.current!.playbackRate = r
                }}
              >
                {r}x
              </button>
            ))}
          </div>
          <button
            className={`ctl ctl--text${captionsOn ? ' is-on' : ''}`}
            aria-pressed={captionsOn}
            aria-label="Captions"
            onClick={() => setCaptionsOn(c => !c)}
          >
            CC
          </button>
          <button className="ctl" onClick={toggleFullscreen} aria-label={fullscreen ? 'Exit full screen' : 'Full screen'}>
            <FullscreenIcon on={fullscreen} />
          </button>
        </div>
        <p className="theater__note">Narration is an AI-generated voice.</p>
      </div>
      <aside className="rail">
        <div className="rail__head">
          <div className="rail__top">
            <button className="btn btn--quiet btn--small" disabled={final.phase === 'grading'} onClick={onClose}>
              Close lesson
            </button>
          </div>
          <h1 className="rail__title">{manifest.title}</h1>
          <div className="tabs" role="tablist">
            {(['chapters', 'questions'] as const).map((t, i) => (
              <button
                key={t}
                role="tab"
                id={`tab-${t}`}
                aria-controls={`panel-${t}`}
                aria-selected={tab === t}
                className={`tab${tab === t ? ' is-on' : ''}`}
                onClick={() => setTab(t)}
              >
                <span className="tab__index num" aria-hidden="true">
                  {String(i + 1).padStart(2, '0')}
                </span>
                {t === 'chapters' ? 'Chapters' : `Questions${ask.thread.length ? ` (${ask.thread.length})` : ''}`}
              </button>
            ))}
          </div>
        </div>
        <div
          className="rail__panel"
          role="tabpanel"
          id="panel-chapters"
          aria-labelledby="tab-chapters"
          hidden={tab !== 'chapters'}
        >
          {manifest.hook && <p className="rail__hook">{manifest.hook}</p>}
          <ol className="chapters">
            {scenes.map(s => {
              const cps = checkpoints.filter(c => checkpointScene(scenes, c).id === s.id)
              return (
                <li key={s.id} className={s.id === current.id && !finalOpen ? 'is-current' : ''}>
                  <button className="chapter" onClick={() => seek(s.start, videoRef.current!.currentTime)}>
                    <span className="chapter__time num">{formatClock(s.start)}</span>
                    <span className="chapter__title">{s.title}</span>
                  </button>
                  {cps.length > 0 && (
                    <ul className="chapter__cps">
                      {cps.map(c => (
                        <li key={c.id} className={`cp-item cp-item--${c.kind} cp-item--${markerState(c.id)}`}>
                          <span className="cp-item__dot" aria-hidden="true" />
                          {c.kind === 'prediction' ? 'Prediction' : 'Quick check'}
                          <span className="cp-item__state">
                            {results[c.id] ? (results[c.id].correct ? 'Correct' : 'Missed') : formatClock(c.time)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              )
            })}
            <li className={finalOpen ? 'is-current' : ''}>
              <button className="chapter" onClick={openFinal}>
                <span className="chapter__time num">{formatClock(duration)}</span>
                <span className="chapter__title">Final question</span>
              </button>
            </li>
          </ol>
        </div>
        <div
          className="rail__panel"
          role="tabpanel"
          id="panel-questions"
          aria-labelledby="tab-questions"
          hidden={tab !== 'questions'}
        >
          <AskThread ask={ask} />
        </div>
        <AskComposer ask={ask} blocked={blocked} />
      </aside>
    </div>
  )
}

export function Theater({ lessonId, onClose }: { lessonId: LessonId; onClose: () => void }) {
  const [loaded, setLoaded] = useState<{ lessonId: LessonId; info: LessonInfo; earlier: Earlier } | null>(null)
  const [error, setError] = useState<{ lessonId: LessonId; message: string } | null>(null)
  const currentLoaded = loaded?.lessonId === lessonId ? loaded : null
  const currentError = error?.lessonId === lessonId ? error.message : null
  const info = currentLoaded?.info
  const hasPlayer = Boolean(info?.manifest)

  useEffect(() => {
    let current = true
    api
      .lesson(lessonId)
      .then(async i => ({
        lessonId,
        info: i,
        earlier: i.set_id ? earlierAnswers(await practice.set(i.set_id)) : { results: {}, passed: null },
      }))
      .then(
        l => current && setLoaded(l),
        e => current && setError({ lessonId, message: errorMessage(e) }),
      )
    return () => {
      current = false
    }
  }, [lessonId])

  useEffect(() => {
    if (hasPlayer) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [hasPlayer, onClose])

  if (currentLoaded?.info.manifest)
    return <Player key={lessonId} lessonId={lessonId} manifest={currentLoaded.info.manifest} earlier={currentLoaded.earlier} onClose={onClose} />
  return (
    <div className="theater theater--message" role="dialog" aria-modal="true" aria-label="Lesson">
      <p className={`theater__msg${currentError ? ' is-error' : ''}`}>
        {currentError
          ? `Could not load this lesson: ${currentError}`
          : info
            ? `This lesson has no video yet (status: ${info.status}).`
            : 'Loading lesson'}
      </p>
      {/* the modal takes the focus from the button that opened it, as the player does */}
      <button className="btn btn--quiet" onClick={onClose} autoFocus>
        Back to galaxy
      </button>
    </div>
  )
}
