import assert from 'node:assert/strict'
import { test } from 'node:test'
import { CORE } from '../src/galaxy/layout.ts'
import { grow } from '../src/galaxy/place.ts'
import { buildModel, LabelGrid, placeLabels, zoomLevels, type Rect } from '../src/galaxy/scene.ts'
import { makeStress } from '../bench/synth.ts'

/** Canvas text measuring without a browser: 0.55 em per character, enough to make long titles collide. */
const fake = {
  font: '10px x',
  measureText: (text: string) => ({ width: text.length * 0.55 * parseFloat(/(\d+(\.\d+)?)px/.exec(fake.font)![1]) }),
}
const ctx = fake as unknown as CanvasRenderingContext2D

const hit = (a: Rect, b: Rect) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y
/** Horizontal space between two labels that share a row (Infinity when their rows do not overlap). */
const rowGap = (a: Rect, b: Rect) =>
  a.y < b.y + b.h && a.y + a.h > b.y ? Math.max(b.x - (a.x + a.w), a.x - (b.x + b.w)) : Infinity

test('labels and cards never overlap or touch each other or the ghost, from far to near zoom on the 2k set', () => {
  const g = makeStress()
  const growth = grow(g, new Map(), new Map())
  const m = buildModel(g, growth.pos, growth.subjectHue)
  const [W, H] = [1440, 844]
  const subject = m.nodes.find(n => n.depth === 1)!
  const topic = m.nodes.find(n => n.depth === 3)!
  let checked = 0
  for (const [k, c] of [
    [0.15, m.byId.get(CORE)!],
    [0.45, m.byId.get(CORE)!],
    [0.8, subject],
    [1.3, subject],
    [2.5, topic],
    [3.6, topic],
    // every subject in the middle at the zooms where areas and topics are labelled side by side
    ...m.nodes.filter(n => n.depth === 1).flatMap(s => [0.6, 1.3, 1.8].map(k => [k, s] as const)),
  ] as const) {
    const toScreen = (p: { x: number; y: number }) => ({ x: (p.x - c.x) * k + W / 2, y: (p.y - c.y) * k + H / 2 })
    const ghost = { x: W / 2 + 20, y: H / 2 - 30, w: 180, h: 24 }
    const forced = new Set([topic.id, topic.parent!])
    const labels = placeLabels(ctx, m, toScreen, W, H, zoomLevels(k), forced, [ghost])
    assert.ok(labels.length > 0, `k ${k}: no labels`)
    for (let i = 0; i < labels.length; i++) {
      assert.ok(!hit(labels[i], ghost), `k ${k}: "${labels[i].n.title}" covers the ghost`)
      for (let j = i + 1; j < labels.length; j++) {
        assert.ok(!hit(labels[i], labels[j]), `k ${k}: "${labels[i].n.title}" overlaps "${labels[j].n.title}"`)
        // side by side, two titles closer than this read as one line ("Printing Technologies 3D Models and Design")
        assert.ok(rowGap(labels[i], labels[j]) >= 8, `k ${k}: "${labels[i].n.title}" touches "${labels[j].n.title}"`)
      }
    }
    if (k >= 2.5) assert.ok(labels.some(l => l.kind === 'card'), `k ${k}: topic cards at near zoom`)
    checked += labels.length
  }
  assert.ok(checked > 100)
})

test('a selected node is always labelled, over any label of a higher tier, from far to near zoom on the 2k set', () => {
  const g = makeStress()
  const growth = grow(g, new Map(), new Map())
  const m = buildModel(g, growth.pos, growth.subjectHue)
  const [W, H] = [1440, 844]
  const subject = m.nodes.find(n => n.depth === 1)!
  const topic = m.nodes.find(n => n.depth === 3)!
  let checked = 0
  for (const [k, c] of [
    [0.15, m.byId.get(CORE)!],
    [0.8, subject],
    [1.3, subject],
    [3.6, topic],
  ] as const) {
    const toScreen = (p: { x: number; y: number }) => ({ x: (p.x - c.x) * k + W / 2, y: (p.y - c.y) * k + H / 2 })
    const onScreen = m.nodes.filter(n => n.depth >= 2).filter(n => {
      const s = toScreen(n)
      return s.x >= 0 && s.y >= 0 && s.x <= W && s.y <= H
    })
    // about 60 areas, topics and concepts per camera, spread over the screen
    for (const n of onScreen.filter((_, i) => i % Math.max(1, Math.floor(onScreen.length / 60)) === 0)) {
      const labels = placeLabels(ctx, m, toScreen, W, H, zoomLevels(k), new Set([n.id]), [])
      assert.ok(labels.some(l => l.n.id === n.id), `k ${k}: "${n.title}" is selected but not labelled`)
      checked++
    }
  }
  assert.ok(checked > 200, `${checked} selections checked`)
})

test('a label keeps 8 px from a neighbour on its row, also across a grid cell boundary', () => {
  const grid = new LabelGrid()
  grid.add({ x: 100, y: 0, w: 90, h: 16 }) // in the second 96 px cell
  assert.equal(grid.fits({ x: 0, y: 0, w: 94, h: 16 }), false) // ends 6 px before it, in the first cell
  assert.equal(grid.fits({ x: 0, y: 0, w: 91, h: 16 }), true) // 9 px
  assert.equal(grid.fits({ x: 0, y: 20, w: 99, h: 16 }), true) // the next row down needs no gap
})
