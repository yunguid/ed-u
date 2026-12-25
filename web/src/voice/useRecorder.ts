import { useEffect, useRef, useState } from 'react'

/** A press shorter than this is a tap: recording continues hands-free until a pause in speech. */
export const HOLD_MS = 350
const SILENCE_STOP_MS = 1500
const MAX_MS = 45_000
/** Frames louder than this count as speech for the hands-free stop. */
const SPEECH_DBFS = -45
const MIME_TYPES = ['audio/webm;codecs=opus', 'audio/mp4']
const BITS_PER_SECOND = 32_000

type Session = {
  pressedAt: number
  mode: 'hold' | 'handsFree'
  stopRequested: boolean
  discard: boolean
  stream?: MediaStream
  recorder?: MediaRecorder
  audio?: AudioContext
  timer?: number
}

/**
 * The microphone behind every mic control. press() starts recording (or, hands-free, stops it); release() ends a
 * held press. The mic is open only while recording: its tracks stop the moment recording ends. onRecorded gets the
 * finished recording (webm/opus, else mp4/AAC, at 32 kb/s).
 */
export function useRecorder(onRecorded: (audio: Blob) => void) {
  const session = useRef<Session | null>(null)
  const deliver = useRef(onRecorded)
  const [listening, setListening] = useState(false)
  const [handsFree, setHandsFree] = useState(false)
  const [level, setLevel] = useState(0)
  const [elapsedMs, setElapsedMs] = useState(0)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    deliver.current = onRecorded
  })

  const stop = () => {
    const s = session.current
    if (!s) return
    if (!s.recorder) {
      s.stopRequested = true // still waiting for the microphone; stop as soon as it opens
      return
    }
    session.current = null
    clearInterval(s.timer)
    if (s.recorder.state !== 'inactive') s.recorder.stop()
    s.stream?.getTracks().forEach(t => t.stop())
    void s.audio?.close().catch(() => {})
    setListening(false)
    setHandsFree(false)
    setLevel(0)
  }

  const start = async (): Promise<boolean> => {
    const s: Session = { pressedAt: performance.now(), mode: 'hold', stopRequested: false, discard: false }
    session.current = s
    setError(null)
    setElapsedMs(0)
    setListening(true)
    if (typeof MediaRecorder === 'undefined') {
      console.error('ed-u: MediaRecorder is not available in this browser')
      setError('This browser does not support audio recording. Type instead.')
      session.current = null
      setListening(false)
      return false
    }
    const mimeType = MIME_TYPES.find(t => MediaRecorder.isTypeSupported(t))
    if (!mimeType) {
      console.error('ed-u: this browser records neither audio/webm;codecs=opus nor audio/mp4')
      setError('This browser cannot record audio in a format ed-u reads. Type instead.')
      session.current = null
      setListening(false)
      return false
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      console.error('ed-u: navigator.mediaDevices.getUserMedia is unavailable')
      setError('Microphone access is unavailable in this browser or context (requires HTTPS or localhost). Type instead.')
      session.current = null
      setListening(false)
      return false
    }
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      })
    } catch (e) {
      console.error('ed-u: microphone unavailable', e)
      setError('The microphone is blocked. Allow it in the address bar, or type instead.')
      if (session.current === s) session.current = null
      setListening(false)
      return false
    }
    if (session.current !== s || s.discard) {
      stream.getTracks().forEach(t => t.stop())
      return true
    }
    const recorder = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: BITS_PER_SECOND })
    const chunks: Blob[] = []
    recorder.ondataavailable = e => {
      if (e.data.size) chunks.push(e.data)
    }
    recorder.onstop = () => {
      if (!s.discard) deliver.current(new Blob(chunks, { type: recorder.mimeType }))
    }
    recorder.start()
    const audio = new AudioContext()
    if (audio.state === 'suspended') void audio.resume().catch(() => {})
    const analyser = audio.createAnalyser()
    analyser.fftSize = 1024
    audio.createMediaStreamSource(stream).connect(analyser)
    const samples = new Float32Array(analyser.fftSize)
    let spoke = false
    let quietSince = performance.now()
    Object.assign(s, { stream, recorder, audio })
    s.timer = window.setInterval(() => {
      analyser.getFloatTimeDomainData(samples)
      const db = 10 * Math.log10(samples.reduce((sum, v) => sum + v * v, 0) / samples.length + 1e-12)
      const now = performance.now()
      setLevel(Math.max(0, Math.min(1, (db + 60) / 45)))
      setElapsedMs(now - s.pressedAt)
      if (db > SPEECH_DBFS) {
        spoke = true
        quietSince = now
      }
      if ((s.mode === 'handsFree' && spoke && now - quietSince > SILENCE_STOP_MS) || now - s.pressedAt > MAX_MS) stop()
    }, 50)
    if (s.stopRequested) stop()
    return true
  }

  /** Starts recording, or ends a hands-free recording. A start returns a promise of whether the mic opened. */
  const press = (): Promise<boolean> | undefined => {
    const s = session.current
    if (!s) return start()
    if (s.mode === 'handsFree') stop()
  }

  /** Ends a held press; a press shorter than HOLD_MS switches to hands-free instead. */
  const release = () => {
    const s = session.current
    if (!s || s.mode !== 'hold') return
    if (performance.now() - s.pressedAt < HOLD_MS) {
      s.mode = 'handsFree'
      setHandsFree(true)
    } else stop()
  }

  useEffect(
    () => () => {
      if (session.current) {
        session.current.discard = true
        stop()
      }
    },
    [],
  )

  return { listening, handsFree, level, elapsedMs, error, press, release }
}
