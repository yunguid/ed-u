import { useEffect, useRef, useState } from 'react'
import { errorMessage, type LessonId } from '../api'
import { askTutor, lessonQuestions, transcribe, type Via } from '../voice/api'
import { useRecorder } from '../voice/useRecorder'

type Status = 'transcribing' | 'unheard' | 'thinking' | 'streaming' | 'done' | 'error'
type Question = {
  key: string
  t: number
  question: string
  via: Via
  status: Status
  answer: string
  seeTime: number | null
  error: string | null
  startedAt: number
}
type Phase = 'idle' | 'listening' | 'transcribing' | 'thinking'

let nextKey = 0

/**
 * The lesson tutor's state: press/release record a spoken question (Q key or the mic), askTyped sends a typed one.
 * Asking pauses the video; after the answer, resumeFrom is where Continue picks up (the start of the caption
 * sentence that was playing).
 */
export function useAsk({
  lessonId,
  video,
  blocked,
  resumePoint,
  onResume,
  onOpen,
}: {
  lessonId: LessonId
  video: () => HTMLVideoElement | null
  /** A checkpoint or the final card is open: no recording. */
  blocked: boolean
  resumePoint: (t: number) => number
  onResume: (t: number) => void
  onOpen: () => void
}) {
  const [thread, setThread] = useState<Question[]>([])
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [phase, setPhaseState] = useState<Phase>('idle')
  const [resumeFrom, setResumeFrom] = useState<number | null>(null)
  const phaseRef = useRef<Phase>('idle')
  const askT = useRef(0)
  const mountedRef = useRef(true)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      abortRef.current?.abort()
      abortRef.current = null
    }
  }, [])

  const setPhase = (p: Phase) => {
    phaseRef.current = p
    setPhaseState(p)
  }
  const update = (key: string, patch: Partial<Question> | ((q: Question) => Partial<Question>)) =>
    setThread(th => th.map(q => (q.key === key ? { ...q, ...(typeof patch === 'function' ? patch(q) : patch) } : q)))
  const add = (question: string, via: Via, status: Status) => {
    const key = `new-${nextKey++}`
    setThread(th => [
      ...th,
      { key, t: askT.current, question, via, status, answer: '', seeTime: null, error: null, startedAt: Date.now() },
    ])
    return key
  }
  const finish = () => {
    if (!mountedRef.current) return
    setPhase('idle')
    // Continue is offered only while the lesson is still paused (the learner may have pressed play meanwhile).
    const v = video()
    if (!v) return
    setResumeFrom(v.paused ? resumePoint(askT.current) : null)
  }
  const begin = () => {
    const v = video()
    if (!v) return
    askT.current = v.currentTime
    v.pause()
    setResumeFrom(null)
    onOpen()
  }

  const run = async (key: string, question: string, via: Via) => {
    setPhase('thinking')
    update(key, { status: 'thinking', startedAt: Date.now() })
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    try {
      const done = await askTutor(
        lessonId,
        { t: askT.current, question, via },
        text => {
          if (!mountedRef.current) return
          update(key, q => ({ status: 'streaming', answer: q.answer + text }))
        },
        controller.signal,
      )
      if (!mountedRef.current) return
      update(key, { status: 'done', seeTime: done.see_time })
    } catch (e) {
      if (!mountedRef.current || controller.signal.aborted) return
      console.error('ed-u: the tutor could not answer', e)
      // A failed answer is not stored, so its streamed part goes too: the thread shows what a reload will show.
      update(key, { status: 'error', error: errorMessage(e), answer: '' })
    } finally {
      if (abortRef.current === controller) abortRef.current = null
      finish()
    }
  }

  const recorder = useRecorder(async audio => {
    if (!mountedRef.current) return
    setPhase('transcribing')
    const key = add('', 'voice', 'transcribing')
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    try {
      const heard = audio.size ? await transcribe(audio, lessonId, controller.signal) : null
      if (abortRef.current === controller) abortRef.current = null
      if (!mountedRef.current || controller.signal.aborted) return
      if (!heard?.speech || !heard.text) {
        update(key, { status: 'unheard' })
        finish()
        return
      }
      update(key, { question: heard.text })
      await run(key, heard.text, 'voice')
    } catch (e) {
      if (abortRef.current === controller) abortRef.current = null
      if (!mountedRef.current || controller.signal.aborted) return
      console.error('ed-u: transcription failed', e)
      update(key, { status: 'error', error: `Transcription failed: ${errorMessage(e)}` })
      finish()
    }
  })

  useEffect(() => {
    let current = true
    lessonQuestions(lessonId).then(
      rows =>
        current &&
        setThread(th => [
          ...rows.map(r => ({
            key: `qa-${r.id}`,
            t: r.t,
            question: r.question,
            via: r.via,
            status: 'done' as const,
            answer: r.answer,
            seeTime: r.see_time,
            error: null,
            startedAt: r.created_at * 1000,
          })),
          ...th,
        ]),
      e => {
        console.error('ed-u: could not load this lesson’s earlier questions', e)
        if (current) setHistoryError(errorMessage(e))
      },
    )
    return () => {
      current = false
    }
  }, [lessonId])

  return {
    thread,
    historyError,
    phase,
    recorder,
    resumeFrom,
    /** Start a spoken question (or finish a hands-free one). */
    press() {
      if (recorder.listening) return recorder.press()
      if (blocked || phaseRef.current !== 'idle') return
      begin()
      setPhase('listening')
      void recorder.press()?.then(opened => {
        if (!opened && mountedRef.current) finish() // the mic could not open: the question is over before it began
      })
    },
    release: recorder.release,
    /** Returns false when a question is already in flight. */
    askTyped(text: string) {
      if (phaseRef.current !== 'idle' || recorder.listening) return false
      begin()
      void run(add(text, 'typed', 'thinking'), text, 'typed')
      return true
    },
    resume() {
      if (resumeFrom === null) return
      onResume(resumeFrom)
      setResumeFrom(null)
    },
    replay(t: number) {
      onResume(t)
      setResumeFrom(null)
    },
    /** The video started playing some other way: the paused question is over. */
    played() {
      setResumeFrom(null)
    },
  }
}

export type Ask = ReturnType<typeof useAsk>
