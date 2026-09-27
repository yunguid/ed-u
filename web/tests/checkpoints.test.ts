import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Checkpoint, Scene } from '../src/api.ts'
import type { Attempt, PracticeSet, SetItem } from '../src/practice/api.ts'
import { checkpointScene, earlierAnswers, restTime, skippedCheck, unansweredChecks } from '../src/theater/checkpoints.ts'

const cp = (id: string, kind: Checkpoint['kind'], time: number): Checkpoint => ({
  id,
  kind,
  time,
  question: `${id}?`,
  options: ['a', 'b', 'c'],
  rewatch_scene: 's1',
})
const CHECKPOINTS = [cp('c3', 'check', 25), cp('c1', 'prediction', 6), cp('c2', 'check', 17.5)]

test('a forward seek stops on the earliest scored check it jumped past, never on a prediction', () => {
  const none = new Set<string>()
  assert.equal(skippedCheck(CHECKPOINTS, none, 10), undefined)
  assert.equal(skippedCheck(CHECKPOINTS, none, 17.5)?.id, 'c2')
  assert.equal(skippedCheck(CHECKPOINTS, none, 30)?.id, 'c2')
  assert.equal(skippedCheck(CHECKPOINTS, new Set(['c2']), 30)?.id, 'c3')
  assert.equal(skippedCheck(CHECKPOINTS, new Set(['c2', 'c3']), 30), undefined)
})

test('the final card lists every scored check not answered in this viewing', () => {
  assert.deepEqual(
    unansweredChecks(CHECKPOINTS, new Set(['c3'])).map(c => c.id),
    ['c2'],
  )
})

// Scene boundaries and checkpoint times as edu.pipeline writes them: sums of 60 fps frame counts, rounded to 1 ms.
const FPS = 60
const at = (frame: number) => Math.round((frame / FPS) * 1000) / 1000
const SCENES: Scene[] = [
  { id: 's1', title: 'one', start: 0, end: at(5033) },
  { id: 's2', title: 'two', start: at(5033), end: at(9784) },
  { id: 's3', title: 'three', start: at(9784), end: at(13743) },
]

test('a paused checkpoint rests on the last frame of the beat it follows, not the first frame after it', () => {
  for (const frame of [2636, 5033, 9784, 17618]) {
    const rest = restTime(cp('c', 'check', at(frame)))
    assert.equal(Math.floor(rest * FPS + 1e-9), frame - 1, `beat ending at frame ${frame} (t=${at(frame)}) rests at ${rest}`)
  }
})

test('a check at the end of a scene belongs to that scene, not to the one starting at the same time', () => {
  assert.equal(checkpointScene(SCENES, cp('c2', 'check', at(9784))).id, 's2')
  assert.equal(checkpointScene(SCENES, cp('c1', 'prediction', at(2636))).id, 's1')
  assert.equal(checkpointScene(SCENES, cp('c3', 'check', at(13743))).id, 's3')
})

/** A lesson's basics set as GET /api/sets/{id} serves it (edu.api.practice._item_view), trimmed to what is read. */
const attempt = (id: number, choice: number, passed: boolean): Attempt => ({
  id,
  item_id: 0,
  status: 'graded',
  score: passed ? 1 : 0,
  passed,
  error: null,
  created_at: id,
  graded_at: id,
  answer: { choice },
  meta: {},
  grade: null,
  files: [],
})
const item = (local_id: string, kind: SetItem['kind'], attempts: Attempt[]): SetItem => ({
  id: attempts[0]?.id ?? 0,
  local_id,
  kind,
  prompt: {},
  attempts,
  hints_shown: [],
  reveal: attempts.length ? (kind === 'written' ? { reference_answer: 'r' } : { correct_choice: 2, feedback: ['f0', 'f1', 'f2'] }) : null,
})
const basics = (result: PracticeSet['result']): PracticeSet => ({
  id: 'set1',
  node_id: 35,
  rung: 'basics',
  lesson_id: '811e58f4b80a',
  items: [
    item('p1', 'prediction', [attempt(1, 2, true)]),
    item('c1', 'mcq', [attempt(2, 0, false), attempt(5, 2, true)]),
    item('c2', 'mcq', []),
    item('final', 'written', [attempt(4, 0, true)]),
  ],
  result,
})

test('a rewatch counts the checkpoints answered in earlier viewings by their first answer, as the gate does', () => {
  const earlier = earlierAnswers(basics({ passed: true, score: 1, attempt_id: 4, mcq_accuracy: 0 }))
  assert.deepEqual(earlier.results, {
    p1: { correct: true, correct_choice: 2, feedback: ['f0', 'f1', 'f2'], first_attempt: true },
    c1: { correct: false, correct_choice: 2, feedback: ['f0', 'f1', 'f2'], first_attempt: true },
  })
  assert.equal(earlier.passed, true)
  // never answered: still asked, and still listed on the final card while the gate is open
  assert.deepEqual(
    unansweredChecks([cp('c1', 'check', 6), cp('c2', 'check', 17.5)], new Set(Object.keys(earlier.results))).map(c => c.id),
    ['c2'],
  )
  assert.equal(earlierAnswers(basics({ passed: false })).passed, false)
  assert.equal(earlierAnswers(basics(null)).passed, null)
})
