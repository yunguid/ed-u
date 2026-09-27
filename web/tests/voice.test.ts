import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { ApiError } from '../src/api.ts'
import { askTutor } from '../src/voice/api.ts'

/** POST /api/lessons/{id}/ask's body as edu.api.tutor writes it: `data: <json>` events, json.dumps (ASCII only). */
const sse = (...events: object[]) => events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('')
const DONE = { type: 'done', qa_id: 7, see_beat: 's3b5', see_time: 165.333 }
const ANSWER = sse(
  { type: 'delta', text: 'Seed D is outside the triangle' },
  { type: 'delta', text: ' but inside its $circumcircle$.' },
  DONE,
)

/** The server's response arrives in these network chunks. */
function serve(t: TestContext, chunks: string[], init: ResponseInit = {}) {
  t.mock.method(globalThis, 'fetch', async () => {
    const bytes = new TextEncoder()
    const body = new ReadableStream({
      start(c) {
        for (const chunk of chunks) c.enqueue(bytes.encode(chunk))
        c.close()
      },
    })
    return new Response(body, { headers: { 'Content-Type': 'text/event-stream' }, ...init })
  })
}

const ask = (onDelta: (text: string) => void = () => {}) =>
  askTutor('delaunay1', { t: 262, question: 'Why does the triangle fail?', via: 'voice' }, onDelta)

test('the answer comes through whole wherever the network splits its events', async t => {
  for (let i = 1; i < ANSWER.length; i++) {
    for (const j of [i + 1, Math.min(i + 40, ANSWER.length)]) {
      serve(t, [ANSWER.slice(0, i), ANSWER.slice(i, j), ANSWER.slice(j)])
      const deltas: string[] = []
      const done = await ask(text => deltas.push(text))
      assert.equal(deltas.join(''), 'Seed D is outside the triangle but inside its $circumcircle$.', `split at ${i}, ${j}`)
      assert.deepEqual(done, DONE)
    }
  }
})

test('an error event rejects with the server message after the text that came before it', async t => {
  const message = 'The tutor declined to answer that. Rephrase it and try again.'
  serve(t, [sse({ type: 'delta', text: 'I can' }, { type: 'error', message })])
  const deltas: string[] = []
  await assert.rejects(ask(text => deltas.push(text)), { message })
  assert.deepEqual(deltas, ['I can'])
})

test('a stream that ends without its done event is an error, not an answer', async t => {
  serve(t, [ANSWER.slice(0, ANSWER.indexOf('data: {"type":"done"'))])
  await assert.rejects(ask(), { message: 'The answer stopped before it finished. Try again.' })
})

test('a refused request rejects with the route status and detail', async t => {
  serve(t, [JSON.stringify({ detail: 'lesson delaunay1 is running, not ready' })], { status: 409 })
  await assert.rejects(ask(), (e: unknown) => {
    assert.ok(e instanceof ApiError)
    assert.equal(e.status, 409)
    assert.equal(e.message, 'lesson delaunay1 is running, not ready')
    return true
  })
})
