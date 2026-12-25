import { stageLabel, type LessonEvent } from './api.ts'

export type TimedLessonEvent = LessonEvent & { at: number }

/** `at` (epoch ms) is the server's publish time when the event carries `ts`, else `receivedAt`. */
export function timed(ev: LessonEvent, receivedAt: number): TimedLessonEvent {
  return { ...ev, at: ev.ts !== undefined ? ev.ts * 1000 : receivedAt }
}
export type StepStatus = 'running' | 'done' | 'error' | 'stopped'
export type Step = { label: string; status: StepStatus; start: number; end: number | null; message: string }
export type Row = { key: string; label: string; scene: boolean; steps: Step[] }

/**
 * Scene steps, read from edu.pipeline's scene progress messages (its events carry no step field).
 * `failsPrevious` marks a step that starts because the one before it failed.
 */
const SCENE_STEPS: { match: RegExp; label: (m: RegExpExecArray) => string; failsPrevious?: boolean }[] = [
  { match: /^Writing the scene code/, label: () => 'Code' },
  { match: /^Probing attempt (\d+)/, label: m => `Probe ${m[1]}` },
  { match: /^Rendering attempt (\d+)/, label: m => `Render ${m[1]}` },
  { match: /^Repairing an? (.+?) problem/, label: m => `Repair (${m[1]})`, failsPrevious: true },
  { match: /^Reviewing the rendered frames/, label: () => 'Frame review' },
  { match: /^Fixing \d+ problems? seen in the frames/, label: () => 'Frame fix' },
  { match: /^The frame fix failed/, label: () => 'Frame fix reverted', failsPrevious: true },
]

export function sceneNumber(id: string) {
  const m = /\d+/.exec(id)
  return m ? Number(m[0]) : Number.MAX_SAFE_INTEGER
}

function close(step: Step | undefined, status: StepStatus, at: number) {
  if (step?.status !== 'running') return
  step.status = status
  step.end = at
}

function sceneEvent(row: Row, ev: TimedLessonEvent) {
  const running = row.steps.at(-1)
  if (ev.status === 'done' || ev.status === 'error') {
    if (running && ev.message) running.message = ev.message
    close(running, ev.status, ev.at)
    return
  }
  const known = SCENE_STEPS.map(s => ({ s, m: s.match.exec(ev.message) })).find(x => x.m)
  close(running, known?.s.failsPrevious ? 'error' : 'done', ev.at)
  const label = known ? known.s.label(known.m!) : ev.message || stageLabel(ev.stage)
  row.steps.push({ label, status: 'running', start: ev.at, end: null, message: ev.message })
}

function stageEvent(row: Row, ev: TimedLessonEvent) {
  let step = row.steps.findLast(s => s.status === 'running')
  if (!step || ev.status === 'start') {
    step = { label: stageLabel(ev.stage), status: 'running', start: ev.at, end: null, message: '' }
    row.steps.push(step)
  }
  if (ev.message) step.message = ev.message
  if (ev.status === 'done' || ev.status === 'error') close(step, ev.status, ev.at)
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** A stage-level error ends the run: a scene it names failed, and whatever else was still running stopped. */
function endRun(rows: Iterable<Row>, failure: TimedLessonEvent) {
  for (const row of rows) {
    const id = row.key.slice('scene:'.length)
    const named = row.scene && new RegExp(`\\bscene ${escapeRegExp(id)}(?=$|\\s|[(),:;]|\\.(?=\\s|$))`).test(failure.message)
    close(row.steps.at(-1), named ? 'error' : 'stopped', failure.at)
  }
}

/**
 * Groups lesson events into rows: one per pipeline stage, and one per scene with its code/probe/repair/render/review
 * steps. Nothing stays running after a stage-level error (except the Apply task's), or once the lesson is `failed`.
 */
export function buildRows(events: TimedLessonEvent[], lessonStatus: string): Row[] {
  const rows = new Map<string, Row>()
  for (const ev of events) {
    const scene = Boolean(ev.scene_id)
    const key = scene ? `scene:${ev.scene_id}` : `stage:${ev.stage}`
    let row = rows.get(key)
    if (!row) {
      row = { key, label: scene ? `Scene ${sceneNumber(ev.scene_id!)}` : stageLabel(ev.stage), scene, steps: [] }
      rows.set(key, row)
    }
    if (scene) sceneEvent(row, ev)
    else stageEvent(row, ev)
    // a failed Apply task does not stop the lesson (edu.pipeline writes it beside narration and the scenes)
    if (!scene && ev.status === 'error' && ev.stage !== 'assignment') endRun(rows.values(), ev)
  }
  const last = events.at(-1)
  if (last && lessonStatus === 'failed') for (const row of rows.values()) close(row.steps.at(-1), 'stopped', last.at)
  const all = [...rows.values()]
  const scenes = all.filter(r => r.scene).sort((a, b) => sceneNumber(a.key) - sceneNumber(b.key))
  const out: Row[] = []
  for (const r of all) {
    if (!r.scene) out.push(r)
    else if (r === all.find(x => x.scene)) out.push(...scenes)
  }
  return out
}

export function rowStatus(row: Row): StepStatus {
  return row.steps.at(-1)!.status
}
