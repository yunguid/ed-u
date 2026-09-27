import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { LessonEvent } from '../src/api.ts'
import { buildRows, rowStatus, timed, type TimedLessonEvent } from '../src/timelineRows.ts'

/** The event sequence edu.pipeline emits (messages copied from pipeline.py), one second apart. */
function events(seq: [string, LessonEvent['status'], string, string?][]): TimedLessonEvent[] {
  return seq.map(([stage, status, message, scene_id], i) => ({ type: 'lesson', lesson_id: 'L', stage, status, message, scene_id, at: i * 1000 }))
}

const RUN: [string, LessonEvent['status'], string, string?][] = [
  ['plan', 'start', 'Researching and planning the lesson'],
  ['plan', 'done', '2 scenes, 14 beats, 2 checkpoints'],
  ['critique', 'start', 'Fact-checking the plan and testing its questions'],
  ['critique', 'done', '0 must-fix and 2 optional issues'],
  ['tts', 'start', 'Narrating 14 of 14 beats'],
  ['tts', 'done', '151 s of narration'],
  ['scenes', 'start', 'Building 2 of 2 scenes'],
  ['scenes', 'progress', 'Writing the scene code', 's1'],
  ['scenes', 'progress', 'Writing the scene code', 's2'],
  ['scenes', 'progress', 'Probing attempt 1', 's1'],
  ['scenes', 'progress', 'Probing attempt 1', 's2'],
  ['scenes', 'progress', 'Repairing a latex problem (attempt 2)', 's2'],
  ['scenes', 'progress', 'Probing attempt 2', 's2'],
  ['scenes', 'progress', 'Rendering attempt 1', 's1'],
  ['scenes', 'progress', 'Reviewing the rendered frames', 's1'],
  ['scenes', 'progress', 'Fixing 2 problems seen in the frames', 's1'],
  ['scenes', 'progress', 'Probing attempt 2', 's1'],
  ['scenes', 'progress', 'Rendering attempt 2', 's1'],
  ['scenes', 'done', 'Scene rendered and reviewed', 's1'],
  ['scenes', 'progress', 'Repairing a latex problem (attempt 3)', 's2'],
  ['scenes', 'progress', 'Probing attempt 3', 's2'],
]

const steps = (rows: ReturnType<typeof buildRows>, label: string) =>
  rows.find(r => r.label === label)!.steps.map(s => `${s.label}:${s.status}`)

test('scene rows break the real pipeline events into code, probe, repair, render and review steps', () => {
  const rows = buildRows(events(RUN), 'running')
  assert.deepEqual(
    rows.map(r => r.label),
    ['Lesson plan', 'Critique', 'Narration', 'Scenes', 'Scene 1', 'Scene 2'],
  )
  assert.deepEqual(steps(rows, 'Scene 1'), [
    'Code:done',
    'Probe 1:done',
    'Render 1:done',
    'Frame review:done',
    'Frame fix:done',
    'Probe 2:done',
    'Render 2:done',
  ])
  assert.deepEqual(steps(rows, 'Scene 2'), [
    'Code:done',
    'Probe 1:error',
    'Repair (latex):done',
    'Probe 2:error',
    'Repair (latex):done',
    'Probe 3:running',
  ])
  assert.equal(rowStatus(rows.find(r => r.label === 'Scene 1')!), 'done')
  assert.equal(rowStatus(rows.find(r => r.label === 'Scene 2')!), 'running')
})

test('a stage-level scenes error fails the scene it names and leaves nothing running', () => {
  const failed = events([
    ...RUN,
    ['scenes', 'error', 'scene s2 (Dot product as projection) failed after 4 attempts, last at probe (latex): ! Undefined control sequence.'],
  ])
  const rows = buildRows(failed, 'failed')
  assert.deepEqual(
    rows.map(r => [r.label, rowStatus(r)]),
    [
      ['Lesson plan', 'done'],
      ['Critique', 'done'],
      ['Narration', 'done'],
      ['Scenes', 'error'],
      ['Scene 1', 'done'],
      ['Scene 2', 'error'],
    ],
  )
  assert.equal(rows.find(r => r.label === 'Scene 2')!.steps.at(-1)!.end, failed.at(-1)!.at)
})

test('a failed Apply task is its own row and the lesson keeps going', () => {
  const run = events([
    ...RUN.slice(0, 5),
    ['assignment', 'start', 'Writing the Apply task and checking its answer key'],
    ...RUN.slice(5, 9),
    ['assignment', 'error', "No Apply task: ValueError: the apply task's answer key failed the blind check. Ask for one from the topic's practice ladder."],
    ...RUN.slice(9),
  ])
  const rows = buildRows(run, 'running')
  assert.deepEqual(
    rows.map(r => [r.label, rowStatus(r)]),
    [
      ['Lesson plan', 'done'],
      ['Critique', 'done'],
      ['Narration', 'done'],
      ['Practice task', 'error'],
      ['Scenes', 'running'],
      ['Scene 1', 'done'],
      ['Scene 2', 'running'],
    ],
  )
})

test('a failed lesson without an error event (e.g. interrupted by a restart) stops its running rows', () => {
  const rows = buildRows(events(RUN), 'failed')
  assert.equal(rowStatus(rows.find(r => r.label === 'Scene 2')!), 'stopped')
  assert.ok(rows.every(r => rowStatus(r) !== 'running'))
})

test('a resumed run after a failure runs again', () => {
  const resumed = events([
    ...RUN,
    ['scenes', 'error', 'scene s2 (Dot product as projection) failed after 4 attempts, last at probe (latex): x'],
    ['scenes', 'start', 'Building 1 of 2 scenes'],
    ['scenes', 'progress', 'Probing attempt 4', 's2'],
  ])
  const rows = buildRows(resumed, 'running')
  assert.equal(rowStatus(rows.find(r => r.label === 'Scenes')!), 'running')
  assert.deepEqual(steps(rows, 'Scene 2').slice(-2), ['Probe 3:error', 'Probe 4:running'])
})

test('elapsed times come from the server timestamps, so events replayed in one burst keep their spacing', () => {
  const receivedAt = 1_790_000_000_000
  const burst: LessonEvent[] = [
    { type: 'lesson', lesson_id: 'L', stage: 'plan', status: 'start', message: 'Researching and planning the lesson', ts: 1_789_999_000.5 },
    { type: 'lesson', lesson_id: 'L', stage: 'plan', status: 'done', message: '2 scenes, 14 beats, 2 checkpoints', ts: 1_789_999_253.25 },
  ]
  const [plan] = buildRows(burst.map(ev => timed(ev, receivedAt)), 'running')
  assert.equal(plan.steps[0].start, 1_789_999_000_500)
  assert.equal(plan.steps[0].end! - plan.steps[0].start, 252_750)
  const { ts: _dropped, ...unstamped } = burst[0]
  assert.equal(timed(unstamped, receivedAt).at, receivedAt)
})
