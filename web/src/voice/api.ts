/** Client functions for the voice routes: transcription (any mic) and the lesson tutor. */
import { ApiError, call, type LessonId } from '../api.ts'

export type Transcript = { text: string; speech: boolean; voiced_s: number; audio_s: number; stt_s: number }
export type Via = 'voice' | 'typed'
/** A stored tutor exchange. see_time: where see_beat starts in the video, or null. */
export type TutorQA = {
  id: number
  t: number
  question: string
  via: Via
  answer: string
  see_beat: string | null
  see_time: number | null
  created_at: number
}
export type AskDone = { type: 'done'; qa_id: number; see_beat: string | null; see_time: number | null }
type AskEvent = { type: 'delta'; text: string } | AskDone | { type: 'error'; message: string }

/** The error of a failed response, read as `call()` in ../api.ts reads it (that helper is not exported). */
async function failure(res: Response): Promise<ApiError> {
  const text = await res.text()
  try {
    const body = JSON.parse(text)
    return new ApiError(res.status, typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body))
  } catch {
    return new ApiError(res.status, text || `${res.status} ${res.statusText}`)
  }
}

/** Posts a recording; with a lesson id the transcriber gets that lesson's vocabulary. */
export async function transcribe(audio: Blob, lessonId?: LessonId, signal?: AbortSignal): Promise<Transcript> {
  const query = lessonId ? `?lesson_id=${encodeURIComponent(lessonId)}` : ''
  const res = await fetch(`/api/transcriptions${query}`, {
    method: 'POST',
    headers: { 'Content-Type': audio.type },
    body: audio,
    signal,
  })
  if (!res.ok) throw await failure(res)
  return res.json()
}

export const lessonQuestions = (lessonId: LessonId) => call<TutorQA[]>('GET', `/api/lessons/${lessonId}/questions`)

/** Splits a text/event-stream body into its `data:` payloads; `rest` is an incomplete trailing event. */
export function sseData(buffer: string): { events: string[]; rest: string } {
  const blocks = buffer.split('\n\n')
  const rest = blocks.pop() ?? ''
  const events = blocks
    .map(b => b.split('\n').filter(l => l.startsWith('data:')).map(l => l.slice(5).trimStart()).join('\n'))
    .filter(Boolean)
  return { events, rest }
}

/** Asks the tutor; calls onDelta with each piece of the answer as it streams and resolves with the done event. */
export async function askTutor(
  lessonId: LessonId,
  body: { t: number; question: string; via: Via },
  onDelta: (text: string) => void,
  signal?: AbortSignal,
): Promise<AskDone> {
  const res = await fetch(`/api/lessons/${lessonId}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok || !res.body) throw await failure(res)
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  const onAbort = () => {
    void reader.cancel(signal?.reason).catch(() => {})
  }
  signal?.addEventListener('abort', onAbort, { once: true })
  let buffer = ''
  try {
    for (;;) {
      if (signal?.aborted) throw signal.reason ?? new DOMException('Aborted', 'AbortError')
      const { value, done } = await reader.read()
      if (signal?.aborted) throw signal.reason ?? new DOMException('Aborted', 'AbortError')
      if (done) break
      const parsed = sseData(buffer + value)
      buffer = parsed.rest
      for (const data of parsed.events) {
        const e = JSON.parse(data) as AskEvent
        if (e.type === 'delta') onDelta(e.text)
        else if (e.type === 'done') return e
        else throw new Error(e.message)
      }
    }
  } finally {
    signal?.removeEventListener('abort', onAbort)
  }
  throw new Error('The answer stopped before it finished. Try again.')
}
