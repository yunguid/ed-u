import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { FinalResult } from '../src/api.ts'
import { gateReasons, highlightRanges, verdictView } from '../src/theater/grade.ts'

/** A /final response built by edu.grading.score (no Claude call): k1 and k3 quote words the answer does not contain. */
const ANSWER = 'The slope between 3 and 3+h works out to six plus h.\nAs h goes to 0\nthe slope approaches 6.'
const GRADED: FinalResult = {
  score: 0.5,
  passed: false,
  verdicts: [
    { id: 'k1', kind: 'required', description: 'Computes the secant slope as $6 + h$.', verdict: 'met', evidence_quote: 'the secant slope is 6 + h', rationale: 'Paraphrased quote: not verbatim.', counted: false },
    { id: 'k2', kind: 'required', description: 'Takes the limit as $h \\to 0$.', verdict: 'met', evidence_quote: 'as h goes to 0 the slope approaches 6', rationale: 'Quote differs only in case and line breaks.', counted: true },
    { id: 'k3', kind: 'misconception', description: 'Treats the derivative as a secant slope for fixed $h$.', verdict: 'met', evidence_quote: 'fixed h gives the derivative', rationale: 'Misconception claimed with a non-verbatim quote.', counted: false },
  ],
  feedback: 'Good.',
  reference_answer: 'The secant slope is $6 + h$; as $h \\to 0$ it approaches $6$.',
  gate: { mcq_accuracy: 1.0, passed: false },
  first_attempt: true,
}

test('verdicts the server did not count are neither credited nor held against the learner', () => {
  const [k1, k2, k3] = GRADED.verdicts.map(verdictView)
  assert.deepEqual([k1.label, k1.tone], ['Not counted', 'neutral'])
  assert.deepEqual([k2.label, k2.tone], ['Met', 'good'])
  assert.deepEqual([k3.label, k3.tone], ['Not counted', 'neutral'])
})

test('quotes are highlighted where the server found them, ignoring case and line breaks', () => {
  const ranges = highlightRanges(ANSWER, GRADED.verdicts.map(v => v.evidence_quote))
  assert.deepEqual(
    ranges.map(([a, b]) => ANSWER.slice(a, b)),
    ['As h goes to 0\nthe slope approaches 6'],
  )
  const [[a, b]] = highlightRanges('Die Straße ist lang', ['STRASSE'])
  assert.equal('Die Straße ist lang'.slice(a, b), 'Straße')
})

test('the gate explains which condition failed', () => {
  assert.deepEqual(gateReasons(GRADED), ['Final answer: 50%. Passing needs 70%.'])

  const skippedChecks: FinalResult = { ...GRADED, score: 1, passed: true, gate: { mcq_accuracy: 0, passed: false } }
  assert.equal(gateReasons(skippedChecks).length, 1)
  assert.match(gateReasons(skippedChecks)[0], /^Quick checks: 0% right on the first try\. Passing needs 75%, and a check you never answered counts as wrong\.$/)

  const misconception: FinalResult = {
    ...GRADED,
    score: 1,
    verdicts: GRADED.verdicts.map(v => (v.id === 'k3' ? { ...v, counted: true } : v)),
  }
  assert.deepEqual(gateReasons(misconception), ['Your answer shows a misconception: Treats the derivative as a secant slope for fixed $h$.'])

  const criticalMissed: FinalResult = { ...GRADED, score: 0.8 }
  assert.deepEqual(gateReasons(criticalMissed), ['Your answer misses a point the rubric marks as essential.'])

  assert.deepEqual(gateReasons({ ...GRADED, score: 1, passed: true, gate: { mcq_accuracy: 1, passed: true } }), [])
})
