/**
 * Shared types, fetch helpers, the one SSE subscription (`onEvent`) and client functions for the library and
 * lesson routes. Each feature keeps the client functions for its own routes in `web/src/<area>/api.ts`.
 */

export type Stage = 'new' | 'started' | 'learned' | 'practiced' | 'mastered'
export type Tier = 'basics' | 'intermediate' | 'advanced'
export type LessonKind = 'overview' | 'concept'
export type LessonId = string

/** The node's latest lesson. gate_failed: its basics gate was decided without passing, so POST lesson starts a retake. */
export type LessonRef = {
  id: LessonId
  kind: LessonKind
  tier: Tier
  status: string
  stage: string | null
  error: string | null
  gate_failed: boolean
}
/** Counts over the node's subtree including itself; each stage counts nodes at that stage or higher. */
export type Rollup = { total: number; started: number; learned: number; practiced: number; mastered: number }

export type GraphNode = {
  id: number
  parent_id: number | null
  ord: number
  depth: number
  title: string
  summary: string
  /** 1 intro, 2 core, 3 advanced, 4 expert */
  difficulty: number
  expandable: boolean
  /** Galaxy world units; null until the client places the node. */
  x: number | null
  y: number | null
  /** Galaxy colour 0-11, set once for a subject. */
  hue: number | null
  stage: Stage
  lesson: LessonRef | null
  rollup: Rollup
}
export type LinkKind = 'builds_on' | 'related'
/** builds_on: src builds on dst. related: symmetric, stored with src_id < dst_id. */
export type GraphLink = { id: number; src_id: number; dst_id: number; kind: LinkKind; why: string }
export type Graph = { nodes: GraphNode[]; links: GraphLink[] }

export type SetResult = { passed: boolean; detail: Record<string, unknown>; decided_at: number }
/** GET /api/nodes/{id}: the node as in the graph plus its surroundings. Lessons and sets are newest first. */
export type NodeDetail = GraphNode & {
  learner_context: string
  path: { id: number; title: string }[]
  children: { id: number; title: string; stage: Stage; summary: string }[]
  links: (GraphLink & { src_title: string; dst_title: string })[]
  lessons: { id: LessonId; kind: LessonKind; tier: Tier; status: string; stage: string | null; error: string | null; created_at: number }[]
  practice_sets: {
    id: string
    rung: 'basics' | 'advanced' | 'assignment'
    lesson_id: LessonId | null
    created_at: number
    result: SetResult | null
  }[]
  placement: { id: number; text: string } | null
}

/** Where the galaxy flies; a new seq re-triggers the same focus. */
export type Focus = { ids: number[]; pulse: boolean; seq: number }
/** A placement's proposed spot, drawn before anything is created. */
export type Ghost = { anchorId: number | null; title: string; umbrellaChildIds: number[] }

export type Scene = { id: string; title: string; start: number; end: number }
export type Checkpoint = {
  id: string
  kind: 'prediction' | 'check'
  time: number
  question: string
  options: string[]
  rewatch_scene: string
}
export type Manifest = {
  lesson_id: LessonId
  node_id: number
  title: string
  hook: string
  learning_goals: string[]
  video: string
  captions: string
  duration: number
  scenes: Scene[]
  checkpoints: Checkpoint[]
  final_question: { question: string }
}
export type LessonInfo = {
  status: string
  stage: string | null
  error: string | null
  kind: LessonKind
  tier: Tier
  /** The lesson's basics set; null until the lesson is ready. */
  set_id: string | null
  manifest: Manifest | null
}

export type CheckpointResult = { correct: boolean; correct_choice: number; feedback: string[]; first_attempt: boolean }

/** GradedCriterion from edu.schemas; `counted` is false when the server discarded the verdict (its quote is not in the answer). */
export type Verdict = {
  id: string
  kind: 'required' | 'misconception'
  description: string
  verdict: 'met' | 'not_met' | 'unclear'
  evidence_quote: string
  rationale: string
  counted: boolean
}
export type FinalResult = {
  score: number
  passed: boolean
  verdicts: Verdict[]
  feedback: string
  reference_answer: string
  gate: { mcq_accuracy: number | null; passed: boolean }
  /** false: a practice answer after the first grading; it cannot change the gate. */
  first_attempt: boolean
}

export type EventStatus = 'start' | 'progress' | 'done' | 'error'
export type JobEvent = {
  type: 'job'
  job_id: string
  kind: 'lesson' | 'placement' | 'practice'
  status: EventStatus
  /** "queued", "running", "done", "<ExceptionType>: <message>" or "cancelled". */
  message: string
  node_id: number | null
  lesson_id: LessonId | null
  placement_id: number | null
  /** lesson {lesson_id, set_ids}; placement {placement_id, action, focus_id, created, moved, links, rejected}; practice {set_id, node_id, rung} */
  result: Record<string, unknown> | null
  ts: number
}
export type LessonEvent = {
  type: 'lesson'
  lesson_id: LessonId
  /** plan | critique | revise | tts | assignment | scenes | assemble */
  stage: string
  scene_id?: string | null
  status: EventStatus
  message: string
  /** Epoch seconds at which the server published the event. */
  ts?: number
}
export type PlacementStatus =
  | 'locating'
  | 'located'
  | 'awaiting_choice'
  | 'generating'
  | 'applied'
  | 'linked'
  | 'failed'
  | 'cancelled'
  | 'undone'
export type PlacementEvent = {
  type: 'placement'
  placement_id: number
  kind: 'topic' | 'expand'
  status: PlacementStatus
  message: string
  /** Preview data (path, rationale, stored context, alternatives, umbrella moves); its type lives in web/src/placement. */
  card?: Record<string, unknown>
  /** Nodes being considered or created, for the galaxy to highlight. */
  node_ids?: number[]
  ts: number
}
export type AttemptEvent = {
  type: 'attempt'
  attempt_id: number
  item_id: number
  set_id: string
  status: 'graded' | 'failed'
  score: number | null
  passed: boolean | null
  set_result: Record<string, unknown> | null
  ts: number
}
/** Not sent by the server: onEvent reports the stream opening (refetch the graph) and dropping. */
export type ConnectionEvent = { type: 'connection'; open: boolean }
export type BusEvent = JobEvent | LessonEvent | PlacementEvent | AttemptEvent | ConnectionEvent

/** Lesson statuses the UI acts on; any other status means generation is queued or running. */
export const LESSON_READY = 'ready'
export const LESSON_FAILED = 'failed'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

async function errorDetail(res: Response): Promise<string> {
  const text = await res.text()
  try {
    const body = JSON.parse(text)
    if (typeof body.detail === 'string') return body.detail
    return JSON.stringify(body.detail ?? body)
  } catch {
    return text || `${res.status} ${res.statusText}`
  }
}

export async function call<T>(method: 'GET' | 'POST' | 'PATCH' | 'DELETE', path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method }
  if (method === 'POST' || method === 'PATCH' || body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' }
    init.body = JSON.stringify(body ?? {})
  }
  const res = await fetch(path, init)
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res))
  return res.json() as Promise<T>
}

type Handler = (e: BusEvent) => void
const handlers = new Set<Handler>()
let source: EventSource | null = null
let retry = 0
let pageListeners = false

function dispatch(e: BusEvent) {
  for (const handler of [...handlers]) handler(e)
}

function connect() {
  retry = 0
  const es = new EventSource('/api/events')
  source = es
  es.onmessage = (msg: MessageEvent<string>) => {
    let ev: BusEvent
    try {
      ev = JSON.parse(msg.data)
    } catch (err) {
      console.error('ed-u: ignoring an unreadable event from /api/events', msg.data, err)
      return
    }
    dispatch(ev)
  }
  es.onopen = () => dispatch({ type: 'connection', open: true })
  es.onerror = () => {
    dispatch({ type: 'connection', open: false })
    if (es.readyState === EventSource.CLOSED) {
      console.error('ed-u: /api/events closed; reconnecting in 3 s')
      source = null
      retry = window.setTimeout(connect, 3000)
    }
  }
}

function disconnect() {
  clearTimeout(retry)
  retry = 0
  source?.close()
  source = null
}

/**
 * Subscribe to every event on the one /api/events stream; returns the unsubscribe function. The stream opens with
 * the first subscriber, closes with the last, reconnects after it drops, and is closed while the page is in the
 * back/forward cache.
 */
export function onEvent(handler: Handler): () => void {
  handlers.add(handler)
  if (!pageListeners) {
    pageListeners = true
    window.addEventListener('pagehide', disconnect)
    window.addEventListener('pageshow', e => {
      if (e.persisted && handlers.size > 0 && !source) connect()
    })
  }
  if (!source && !retry) connect()
  return () => {
    handlers.delete(handler)
    if (handlers.size === 0) disconnect()
  }
}

type Ok = { ok: boolean }
/** stage is null while queued. */
export type ActiveLesson = { id: LessonId; node_id: number; title: string; status: 'queued' | 'running'; stage: string | null }
/** job_id is null when the server started nothing: the node's latest lesson is ready and is not a failed gate. */
export type LessonStart = { lesson_id: LessonId; job_id: string | null }
export type NodeFields = { parent_id?: number | null; ord?: number; title?: string; summary?: string; learner_context?: string; expandable?: boolean }
export type Position = { id: number; x: number; y: number; hue?: number | null }

export const api = {
  graph: () => call<Graph>('GET', '/api/graph'),
  node: (id: number) => call<NodeDetail>('GET', `/api/nodes/${id}`),
  createNode: (body: { title: string; parent_id?: number | null; summary?: string; difficulty?: number }) =>
    call<GraphNode>('POST', '/api/nodes', body),
  /** Only the given fields change; parent_id moves the node (and clears its subtree's positions). */
  patchNode: (id: number, fields: NodeFields) => call<GraphNode>('PATCH', `/api/nodes/${id}`, fields),
  deleteNode: (id: number) => call<{ deleted: number }>('DELETE', `/api/nodes/${id}`),
  addLink: (body: { src_id: number; dst_id: number; kind: LinkKind; why?: string }) =>
    call<GraphLink>('POST', '/api/links', body),
  deleteLink: (id: number) => call<Ok>('DELETE', `/api/links/${id}`),
  /** Insert-only: returns the stored positions, which win over the ones sent. */
  placePositions: (positions: Position[]) =>
    call<{ positions: Required<Position>[] }>('POST', '/api/layout', { positions }),
  /** Lessons being generated: running first, then the queue in order. */
  activeLessons: () => call<ActiveLesson[]>('GET', '/api/lessons/active'),
  startLesson: (nodeId: number) => call<LessonStart>('POST', `/api/nodes/${nodeId}/lesson`),
  lesson: (id: LessonId) => call<LessonInfo>('GET', `/api/lessons/${id}`),
  answerCheckpoint: (id: LessonId, cid: string, choice: number, rewatched: boolean) =>
    call<CheckpointResult>('POST', `/api/lessons/${id}/checkpoints/${cid}`, { choice, rewatched }),
  submitFinal: (id: LessonId, answer: string, via: 'voice' | 'typed' = 'typed') =>
    call<FinalResult>('POST', `/api/lessons/${id}/final`, { answer, via }),
}

export type LessonPhase = 'none' | 'generating' | 'ready' | 'failed'

export function lessonPhase(lesson: LessonRef | null): LessonPhase {
  if (!lesson) return 'none'
  if (lesson.status === LESSON_READY) return 'ready'
  if (lesson.status === LESSON_FAILED) return 'failed'
  return 'generating'
}

const STAGE_LABELS: Record<string, string> = {
  plan: 'Lesson plan',
  critique: 'Critique',
  revise: 'Revision',
  tts: 'Narration',
  assignment: 'Practice task',
  scenes: 'Scenes',
  assemble: 'Assembly',
}

export function stageLabel(stage: string | null | undefined): string {
  if (!stage) return 'Queued'
  const known = STAGE_LABELS[stage]
  if (known) return known
  const words = stage.replace(/[_-]+/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

const STAGE_ACTIVITY: Record<string, string> = {
  plan: 'Planning',
  critique: 'Critiquing plan',
  revise: 'Revising plan',
  tts: 'Narrating',
  assignment: 'Writing a practice task',
  scenes: 'Building scenes',
  assemble: 'Assembling',
}

/** What a generating lesson is doing, phrased for a node card. */
export function stageActivity(stage: string | null | undefined): string {
  if (!stage) return 'Queued'
  return STAGE_ACTIVITY[stage] ?? 'Generating'
}

export const LEARNING_STAGE_LABEL: Record<Stage, string> = {
  new: 'New',
  started: 'Started',
  learned: 'Learned',
  practiced: 'Practiced',
  mastered: 'Mastered',
}

export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export function formatElapsed(ms: number): string {
  const s = ms / 1000
  return s < 60 ? `${s.toFixed(1)} s` : formatClock(s)
}

export function percent(x: number | null | undefined): string {
  return x === null || x === undefined ? 'n/a' : `${Math.round(x * 100)}%`
}
