import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { GraphNode } from '../src/api.ts'
import { clampViewport, computeViewFor, MIN_K, normalizeWheelDelta, pickLabelHit } from '../src/galaxy/CanvasGalaxy.ts'
import { grow } from '../src/galaxy/place.ts'
import { buildModel, clearTextWidths, ellipsize, matchNodes, MAX_TEXT_CACHE, rgba, type Label, type RNode } from '../src/galaxy/scene.ts'
import { makeLibrary } from '../bench/synth.ts'

function makeNode(overrides: Partial<GraphNode> & { id: number; title: string }): GraphNode {
  return {
    parent_id: null,
    ord: 0,
    depth: 0,
    summary: '',
    difficulty: 1,
    expandable: false,
    x: null,
    y: null,
    hue: null,
    stage: 'new',
    lesson: null,
    rollup: { total: 1, started: 0, learned: 0, practiced: 0, mastered: 0 },
    ...overrides,
  }
}

function makeFakeCtx() {
  let calls = 0
  const fake = {
    font: '12px x',
    measureText(text: string) {
      calls++
      return { width: text.length * 8 }
    },
  }
  return { ctx: fake as unknown as CanvasRenderingContext2D, calls: () => calls }
}

test('buildModel pre-groups treeEdgesByColor, coreEdges, linkNeighbors, and linksByNode', () => {
  const g = makeLibrary()
  const growth = grow(g, new Map(), new Map())
  const m = buildModel(g, growth.pos, growth.subjectHue)

  const subjects = m.nodes.filter(n => n.depth === 1)
  assert.equal(m.coreEdges.length, subjects.length)
  for (const [p, c] of m.coreEdges) {
    assert.equal(p.depth, 0)
    assert.equal(c.depth, 1)
  }

  let groupedCount = 0
  const seenColors = new Set<string>()
  for (const group of m.treeEdgesByColor) {
    assert.ok(!seenColors.has(group.color), `duplicate color group ${group.color}`)
    seenColors.add(group.color)
    assert.equal(group.stroke, rgba(group.color, 0.26))
    for (const [p, c] of group.edges) {
      assert.ok(p.depth > 0, 'core spokes should not appear in treeEdgesByColor')
      assert.equal(c.color, group.color)
    }
    groupedCount += group.edges.length
  }
  assert.equal(groupedCount + m.coreEdges.length, m.treeEdges.length)

  assert.ok(m.links.length > 0)
  for (const [a, b] of m.links) {
    const na = m.linkNeighbors.get(a.id) ?? []
    const nb = m.linkNeighbors.get(b.id) ?? []
    assert.ok(na.includes(b.id), `linkNeighbors(${a.id}) missing ${b.id}`)
    assert.ok(nb.includes(a.id), `linkNeighbors(${b.id}) missing ${a.id}`)
    assert.equal(new Set(na).size, na.length, 'linkNeighbors must deduplicate')
    assert.ok((m.linksByNode.get(a.id) ?? []).some(([x, y]) => x.id === a.id && y.id === b.id))
    assert.ok((m.linksByNode.get(b.id) ?? []).some(([x, y]) => x.id === a.id && y.id === b.id))
  }
})

test('matchNodes ranks title prefix > title word-start > title substring > summary match, and returns all matches', () => {
  assert.deepEqual(matchNodes([], 'fourier'), [])

  const nodes: GraphNode[] = [
    makeNode({ id: 1, depth: 2, title: 'Signal Decomposition', summary: 'Breaks waves into Fourier components.' }),
    makeNode({ id: 2, depth: 2, title: 'Refourierization', summary: '' }),
    makeNode({ id: 3, depth: 2, title: 'Fast Fourier Transform', summary: '' }),
    makeNode({ id: 4, depth: 2, title: 'Fourier Analysis', summary: '' }),
    makeNode({ id: 5, depth: 1, title: 'Fourier', summary: '' }),
    makeNode({ id: 6, depth: 0, title: 'Unrelated Topic', summary: 'Nothing here' }),
  ]

  assert.deepEqual(matchNodes(nodes, '   '), [])
  assert.deepEqual(
    matchNodes(nodes, 'FOURIER').map(n => n.id),
    [5, 4, 3, 2, 1],
  )

  // More than 8 matches: matchNodes returns every match so the UI can report total count.
  const many = Array.from({ length: 12 }, (_, i) =>
    makeNode({ id: 100 + i, depth: 2, title: `Topic ${i}`, summary: 'Covers quantum entanglement' }),
  )
  const hits = matchNodes(many, 'quantum')
  assert.equal(hits.length, 12)
})

test('ellipsize truncates with an ellipsis, caches results, and resets when bounded cache fills', () => {
  clearTextWidths()
  const { ctx, calls } = makeFakeCtx()
  const font = '500 12.5px mono'

  assert.equal(ellipsize(ctx, font, 'Short', 80), 'Short')
  const truncated = ellipsize(ctx, font, 'A Very Long Topic Title Indeed', 80)
  assert.ok(truncated.endsWith('…'))
  assert.ok(truncated.length * 8 <= 80)

  const afterFirst = calls()
  assert.equal(ellipsize(ctx, font, 'A Very Long Topic Title Indeed', 80), truncated)
  assert.equal(calls(), afterFirst, 'second ellipsize call should hit cache without measuring text')

  clearTextWidths()
  assert.equal(ellipsize(ctx, font, 'A Very Long Topic Title Indeed', 80), truncated)
  assert.ok(calls() > afterFirst, 'clearTextWidths should clear the ellipsize cache')

  // Exercising beyond MAX_TEXT_CACHE stays functional and bounded.
  clearTextWidths()
  for (let i = 0; i < MAX_TEXT_CACHE + 25; i++) {
    const out = ellipsize(ctx, font, `Long title number ${i} exceeding width`, 80)
    assert.ok(out.endsWith('…'))
  }
})

test('viewport clamping, view framing, wheel normalization, and card/label hit-testing handle edge cases', () => {
  assert.deepEqual(clampViewport(390, 844, 420), { availW: 120, availH: 844 })
  assert.deepEqual(clampViewport(1440, 60, 0), { availW: 1440, availH: 120 })
  assert.deepEqual(clampViewport(1440, 844, 420), { availW: 1020, availH: 844 })

  // Narrow & short viewport with large rightPad still produces a positive, finite scale >= MIN_K.
  const pts = [
    { x: -200, y: -150 },
    { x: 200, y: 150 },
  ]
  const narrow = computeViewFor(pts, 160, 90, 420, 2.6)
  assert.ok(Number.isFinite(narrow.cx) && Number.isFinite(narrow.cy))
  assert.ok(narrow.k >= MIN_K && narrow.k <= 2.6)

  const desktop = computeViewFor(pts, 1440, 900, 420, 2.6)
  const centered = computeViewFor(pts, 1440, 900, 0, 2.6)
  assert.ok(desktop.cx > centered.cx, 'rightPad shifts camera centre right so content clears the right drawer')
  assert.deepEqual(computeViewFor([], 1440, 900, 0, 2.6), { cx: 0, cy: 0, k: 0.5 })

  assert.equal(normalizeWheelDelta(12, 0, 800), 12)
  assert.equal(normalizeWheelDelta(3, 1, 800), 48)
  assert.equal(normalizeWheelDelta(-1, 2, 800), -800)

  const dummyNode = (id: number): RNode => ({
    id,
    title: `Node ${id}`,
    parent: 0,
    depth: 3,
    subject: 1,
    stage: 'new',
    x: 0,
    y: 0,
    kids: [],
    color: '#FC6255',
  })
  const labels: Label[] = [
    { n: dummyNode(10), kind: 'topic', x: 100, y: 100, w: 80, h: 16, alpha: 1, font: '12px sans', track: 0 },
    { n: dummyNode(20), kind: 'card', x: 200, y: 200, w: 150, h: 40, alpha: 1, font: '12px mono', track: 0 },
    { n: dummyNode(30), kind: 'card', x: 400, y: 200, w: 150, h: 40, alpha: 0.005, font: '12px mono', track: 0 },
  ]
  assert.equal(pickLabelHit(labels, 250, 220, 'card'), 20)
  assert.equal(pickLabelHit(labels, 250, 220, 'label'), null)
  assert.equal(pickLabelHit(labels, 120, 108, 'label'), 10)
  assert.equal(pickLabelHit(labels, 120, 108, 'card'), null)
  assert.equal(pickLabelHit(labels, 450, 220, 'card'), null, 'faded-out labels are not hit-testable')
  assert.equal(pickLabelHit(labels, 10, 10), null)
})
