import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import type { LessonEvent } from '../src/api.ts'
import { splitTex } from '../src/texParse.ts'
import { buildRows, rowStatus, type TimedLessonEvent } from '../src/timelineRows.ts'
import { askTutor } from '../src/voice/api.ts'

test('splitTex applies pandoc dollar rule so currency stays plain text', () => {
  assert.deepEqual(splitTex('$30 million and $90 million'), [{ kind: 'text', value: '$30 million and $90 million' }])
  assert.deepEqual(splitTex('Costs $5-$10 per unit'), [{ kind: 'text', value: 'Costs $5-$10 per unit' }])
  assert.deepEqual(splitTex('US$30 and US$90'), [{ kind: 'text', value: 'US$30 and US$90' }])
  assert.deepEqual(splitTex('$ x $ and $y $ and $z$2'), [{ kind: 'text', value: '$ x $ and $y $ and $z$2' }])
})

test('splitTex parses inline and display math and unescapes escaped dollars', () => {
  assert.deepEqual(splitTex('Solve $x^2 + y^2$ for $x$.'), [
    { kind: 'text', value: 'Solve ' },
    { kind: 'math', tex: 'x^2 + y^2', display: false },
    { kind: 'text', value: ' for ' },
    { kind: 'math', tex: 'x', display: false },
    { kind: 'text', value: '.' },
  ])
  assert.deepEqual(splitTex('Price is \\$50, not \\$x\\$ or $x\\$'), [
    { kind: 'text', value: 'Price is $50, not $x$ or $x$' },
  ])
  assert.deepEqual(splitTex('Before\n$$\na^2 + b^2 = c^2\n$$\nAfter'), [
    { kind: 'text', value: 'Before\n' },
    { kind: 'math', tex: '\na^2 + b^2 = c^2\n', display: true },
    { kind: 'text', value: '\nAfter' },
  ])
})

function evs(seq: [string, LessonEvent['status'], string, string?][]): TimedLessonEvent[] {
  return seq.map(([stage, status, message, scene_id], i) => ({
    type: 'lesson',
    lesson_id: 'L',
    stage,
    status,
    message,
    scene_id,
    at: i * 1000,
  }))
}

test('timelineRows escapes regex special characters in scene IDs without false matches', () => {
  const rows = buildRows(
    evs([
      ['scenes', 'start', 'Building scenes'],
      ['scenes', 'progress', 'Probing attempt 1', 's[1]'],
      ['scenes', 'progress', 'Probing attempt 1', 's1.2'],
      ['scenes', 'progress', 'Probing attempt 1', 's1+'],
      ['scenes', 'progress', 'Probing attempt 1', 's(4)'],
      ['scenes', 'error', 'scene s[1] (Intro) failed after 2 attempts'],
    ]),
    'failed',
  )
  const byKey = new Map(rows.map(r => [r.key, rowStatus(r)]))
  assert.equal(byKey.get('scene:s[1]'), 'error')
  assert.equal(byKey.get('scene:s1.2'), 'stopped')
  assert.equal(byKey.get('scene:s1+'), 'stopped')
  assert.equal(byKey.get('scene:s(4)'), 'stopped')

  const dotMismatch = buildRows(
    evs([
      ['scenes', 'start', 'Building scenes'],
      ['scenes', 'progress', 'Probing attempt 1', 's1.2'],
      ['scenes', 'progress', 'Probing attempt 1', 's1+'],
      ['scenes', 'error', 'scene s1X2 (Other) and scene s11 failed'],
    ]),
    'failed',
  )
  assert.equal(rowStatus(dotMismatch.find(r => r.key === 'scene:s1.2')!), 'stopped')
  assert.equal(rowStatus(dotMismatch.find(r => r.key === 'scene:s1+')!), 'stopped')
})

test('askTutor passes AbortSignal to fetch and aborts an in-flight stream', async (t: TestContext) => {
  const controller = new AbortController()
  let receivedSignal: AbortSignal | null | undefined
  const gate: { release: () => void } = { release: () => {} }

  t.mock.method(globalThis, 'fetch', async (_url: unknown, init?: RequestInit) => {
    receivedSignal = init?.signal
    const encoder = new TextEncoder()
    const body = new ReadableStream<Uint8Array>({
      async start(c) {
        c.enqueue(encoder.encode(`data: ${JSON.stringify({ type: 'delta', text: 'Part 1' })}\n\n`))
        await new Promise<void>(resolve => {
          gate.release = resolve
        })
        c.enqueue(encoder.encode(`data: ${JSON.stringify({ type: 'delta', text: 'Part 2' })}\n\n`))
        c.close()
      },
    })
    return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })
  })

  const deltas: string[] = []
  const promise = askTutor(
    'lesson-1',
    { t: 12, question: 'Why?', via: 'typed' },
    text => {
      deltas.push(text)
      controller.abort(new DOMException('Cancelled', 'AbortError'))
    },
    controller.signal,
  )

  await assert.rejects(promise, (err: unknown) => err instanceof DOMException && err.name === 'AbortError')
  gate.release()
  assert.equal(receivedSignal, controller.signal)
  assert.deepEqual(deltas, ['Part 1'])
})

test('askTutor rejects immediately when passed an already-aborted AbortSignal', async (t: TestContext) => {
  const controller = new AbortController()
  controller.abort(new DOMException('Already aborted', 'AbortError'))
  let receivedSignal: AbortSignal | null | undefined

  t.mock.method(globalThis, 'fetch', async (_url: unknown, init?: RequestInit) => {
    receivedSignal = init?.signal
    if (init?.signal?.aborted) throw init.signal.reason
    return new Response(null, { status: 200 })
  })

  await assert.rejects(
    askTutor('lesson-1', { t: 0, question: 'Hi', via: 'typed' }, () => {}, controller.signal),
    (err: unknown) => err instanceof DOMException && err.name === 'AbortError',
  )
  assert.equal(receivedSignal, controller.signal)
})
