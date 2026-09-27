import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Graph } from '../src/api.ts'
import { assignHues, CORE, GALAXY_GAP, insert, layoutAll, RAD, type HueSubject, type Library, type LNode, type Positions } from '../src/galaxy/layout.ts'
import { toLibrary } from '../src/galaxy/place.ts'
import { displacement, makeLibrary, makeStress, overlaps, rng, withArea, withChildren, withSubject } from '../bench/synth.ts'

const NONE = { same: 0, cross: 0 }

/**
 * Lay out g0, then insert each step's additions: nothing placed before may move, and every node gets a position.
 * outward: for each new subtree under a node other than the core, how far (radians) its root sits from the outward
 * direction (grandparent -> parent), where the layout fans children.
 */
function grow(g0: Graph, steps: (g: Graph, i: number) => Graph, n: number) {
  let g = g0
  let pos = layoutAll(toLibrary(g))
  const start = overlaps(toLibrary(g), pos)
  let widened = 0
  const outward: number[] = []
  for (let i = 0; i < n; i++) {
    g = steps(g, i)
    const lib = toLibrary(g)
    const res = insert(lib, pos)
    const d = displacement(pos, res.pos)
    assert.equal(d.moved, 0, `step ${i}: ${d.moved} existing nodes moved (max ${d.max.toFixed(2)} units)`)
    assert.equal(res.pos.size, g.nodes.length + 1, `step ${i}: every node and the core are placed`)
    assert.ok(res.stats.minClearance >= 0, `step ${i}: min clearance ${res.stats.minClearance}`)
    widened += res.stats.widened
    const parent = new Map(lib.nodes.map(m => [m.id, m.parent]))
    for (const m of lib.nodes)
      if (!pos.has(m.id) && m.parent !== null && m.parent !== CORE && pos.has(m.parent)) {
        const [c, p, gp] = [res.pos.get(m.id)!, pos.get(m.parent)!, pos.get(parent.get(m.parent)!)!]
        const off = Math.atan2(c.y - p.y, c.x - p.x) - Math.atan2(p.y - gp.y, p.x - gp.x)
        outward.push(Math.abs(Math.atan2(Math.sin(off), Math.cos(off))))
      }
    pos = res.pos
  }
  return { g, pos, start, end: overlaps(toLibrary(g), pos), widened, outward }
}

const deg = (rad: number) => (rad * 180) / Math.PI
const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length

const subjects = (g: Graph) => g.nodes.filter(n => n.parent_id === null)
const leafTopics = (g: Graph) => g.nodes.filter(n => n.depth === 2 && !g.nodes.some(m => m.parent_id === n.id))

for (const [name, make] of [
  ['345-node library', makeLibrary],
  ['2k set', makeStress],
] as const) {
  test(`${name}: 25 sequential random inserts move nothing, overlap nothing and fan outward`, t => {
    const r = rng(5)
    const run = grow(
      make(),
      g => {
        const kind = r()
        if (kind < 0.15) return withArea(g, subjects(g)[Math.floor(r() * 8)].id, 4 + Math.floor(r() * 4))
        if (kind < 0.55) {
          const areas = g.nodes.filter(n => n.depth === 1)
          return withChildren(g, areas[Math.floor(r() * areas.length)].id, 1 + Math.floor(r() * 3), 'Topic')
        }
        const ts = leafTopics(g)
        return withChildren(g, ts[Math.floor(r() * ts.length)].id, 3 + Math.floor(r() * 5), 'Concept')
      },
      25,
    )
    assert.deepEqual(run.start, NONE)
    assert.deepEqual(run.end, NONE)
    assert.equal(run.widened, 0, 'every insert found a spot within 3.2x of its parent ring')
    // measured 38.6 (library) and 26.0 deg (2k set); without the cost's angle term 64.2 and 59.2
    t.diagnostic(`${run.outward.length} new subtrees, mean ${deg(mean(run.outward)).toFixed(1)} deg off outward`)
    assert.ok(deg(mean(run.outward)) <= 50, `new subtrees sit ${deg(mean(run.outward)).toFixed(1)} deg off outward on average`)
  })
}

/** Total length of the soft links in a layout. */
const linkLength = (lib: Library, pos: Positions) => lib.links.reduce((s, l) => s + Math.hypot(pos.get(l.a)!.x - pos.get(l.b)!.x, pos.get(l.a)!.y - pos.get(l.b)!.y), 0)

for (const [name, make, most] of [
  ['345-node library', makeLibrary, 0.6],
  ['2k set', makeStress, 0.7],
] as const) {
  test(`${name}: ordering children toward their links shortens the soft links`, t => {
    // measured 0.48 (library) and 0.61 (2k set) of the length the same layout has when it ignores the links
    const lib = toLibrary(make())
    const ratio = linkLength(lib, layoutAll(lib)) / linkLength(lib, layoutAll({ nodes: lib.nodes, links: [] }))
    t.diagnostic(`${lib.links.length} links: ${ratio.toFixed(3)} of the link-blind length`)
    assert.ok(ratio <= most, `link-aware layout: ${ratio.toFixed(3)} of the link-blind link length`)
  })
}

test('a new subject is inserted toward what it links to', () => {
  // Music Theory relates to physics and maths topics; the same subject without those links is placed by distance alone
  const g0 = makeLibrary()
  const pos = layoutAll(toLibrary(g0))
  const g = withSubject(g0)
  const fresh = g.links.filter(l => !g0.links.some(m => m.id === l.id))
  assert.equal(fresh.length, 4)
  const newLinks = (p: Positions) => fresh.map(l => Math.hypot(p.get(l.src_id)!.x - p.get(l.dst_id)!.x, p.get(l.src_id)!.y - p.get(l.dst_id)!.y))
  const linked = mean(newLinks(insert(toLibrary(g), pos).pos))
  const blind = mean(newLinks(insert({ ...toLibrary(g), links: toLibrary(g0).links }, pos).pos))
  // measured 809 vs 939 units
  assert.ok(linked <= 0.9 * blind, `mean new link ${linked.toFixed(0)} units with the links vs ${blind.toFixed(0)} without`)
})

const subjectAt = (id: number, x: number, y: number, hue: number | null): HueSubject => ({ id, x, y, hue, inherit: null })

test('a later subject takes the free hue farthest from its 3 nearest galaxies', () => {
  // HUE_DEG: 0 5, 1 35, 2 100, 3 165, 4 195, 5 230, 6 275, 7 310 (base); 8 25, 9 90, 10 195, 11 345 (pale).
  // The new subject sits between hues 1 and 2, with 3 next nearest; 5 and 6 are far away. Free base hues: 0 (30 deg
  // from its nearest three) and 7 (85 deg); the pale ones are at most 50 deg away.
  const hues = assignHues([
    subjectAt(1, 1000, 0, 1),
    subjectAt(2, 0, 1000, 2),
    subjectAt(3, -1000, 0, 3),
    subjectAt(4, 0, -1000, 4),
    subjectAt(5, 6000, 6000, 5),
    subjectAt(6, -6000, 6000, 6),
    subjectAt(7, 700, 700, null),
  ])
  assert.deepEqual([...hues], [[7, 7]])
})

test('a base hue wins over its pale variant at the same distance', () => {
  // one subject coloured 0 (5 deg): the farthest hues are base 4 and pale 10, both 195 deg
  assert.deepEqual([...assignHues([subjectAt(1, 1000, 0, 0), subjectAt(2, 0, 1000, null)])], [[2, 4]])
})

test('adversarial growth: 30 topics into one area, one at a time', () => {
  const g0 = makeLibrary()
  const area = g0.nodes.find(n => n.depth === 1)!.id
  const run = grow(g0, g => withChildren(g, area, 1, 'Topic'), 30)
  assert.deepEqual(run.end, NONE)
  assert.equal(run.widened, 0)
})

test('adversarial growth: expand all 6 topics of one area, 8 concepts each', () => {
  const g0 = makeLibrary()
  const area = g0.nodes.filter(n => n.depth === 1)[6] // the first area of the second subject
  const topics = g0.nodes.filter(n => n.parent_id === area.id)
  const run = grow(g0, (g, i) => withChildren(g, topics[i].id, 8, 'Concept'), 6)
  assert.deepEqual(run.end, NONE)
  assert.equal(run.widened, 0)
})

test('adversarial growth: 8 new subjects in a row', () => {
  const run = grow(makeLibrary(), (g, i) => withSubject(g, `Music Theory ${i + 1}`), 8)
  assert.equal(subjects(run.g).length, 16)
  assert.deepEqual(run.end, NONE)
  assert.equal(run.widened, 0)
})

test('a depth-8 chain of expands (6 children each, down to store depth 7) moves nothing and overlaps nothing', () => {
  let g = makeLibrary()
  let pos = layoutAll(toLibrary(g))
  let parent = leafTopics(g)[0].id
  for (let depth = 3; depth <= 7; depth++) {
    const before = g.nodes.length
    g = withChildren(g, parent, 6, `D${depth}`)
    const res = insert(toLibrary(g), pos)
    assert.equal(displacement(pos, res.pos).moved, 0)
    pos = res.pos
    parent = g.nodes[before].id
  }
  assert.equal(Math.max(...g.nodes.map(n => n.depth)), 7)
  assert.equal(Math.max(...toLibrary(g).nodes.map(n => n.depth)), 8)
  assert.deepEqual(overlaps(toLibrary(g), pos), NONE)
})

test('an insert whose parent ring is fully enclosed is placed by the widened search, moving nothing', () => {
  // Subject 1 > area 2 > topic 3, laid out normally; subject 4's areas then fill an 80-unit grid around the topic, so
  // every candidate within 3.2x of the topic's child ring is closer than a cross-subject clearance to one of them.
  const own: LNode[] = [
    { id: CORE, parent: null, depth: 0, subject: -1 },
    { id: 1, parent: CORE, depth: 1, subject: 1 },
    { id: 2, parent: 1, depth: 2, subject: 1 },
    { id: 3, parent: 2, depth: 3, subject: 1 },
  ]
  const pos: Positions = layoutAll({ nodes: own, links: [] })
  const topic = pos.get(3)!
  const filler: LNode[] = [{ id: 4, parent: CORE, depth: 1, subject: 4 }]
  pos.set(4, { x: 5000, y: 0 })
  let id = 100
  for (let gx = -3; gx <= 3; gx++)
    for (let gy = -3; gy <= 3; gy++) {
      filler.push({ id, parent: 4, depth: 2, subject: 4 })
      pos.set(id++, { x: topic.x + gx * 80, y: topic.y + gy * 80 })
    }
  const before: Library = { nodes: [...own, ...filler], links: [] }
  const after: Library = { nodes: [...before.nodes, { id: 999, parent: 3, depth: 4, subject: 1 }], links: [] }

  const res = insert(after, pos)
  assert.equal(res.stats.widened, 1)
  assert.equal(displacement(pos, res.pos).moved, 0)
  assert.ok(res.stats.minClearance >= 0, `clearance ${res.stats.minClearance}`)
  const c = res.pos.get(999)!
  const ring = 34 // RMIN for a topic's children; the topic has none placed
  assert.ok(Math.hypot(c.x - topic.x, c.y - topic.y) > 3.2 * ring, 'placed beyond the normal candidate range')
  // no new overlap: the new node clears every filler area by the cross-subject gap
  for (const n of filler.slice(1)) {
    const p = pos.get(n.id)!
    assert.ok(Math.hypot(p.x - c.x, p.y - c.y) >= RAD[4] + RAD[2] + GALAXY_GAP)
  }
  const o0 = overlaps(before, pos)
  const o1 = overlaps(after, res.pos)
  assert.deepEqual(o1, o0)
})

test('a new node over nodes that already have positions leaves them where they are', () => {
  // Subject 1's subtree keeps its positions while a new node 99 becomes its parent (what a tab holds when a move's
  // cleared positions reach it late); 98 is a new node under one of the kept areas.
  const base: LNode[] = [{ id: CORE, parent: null, depth: 0, subject: -1 }]
  for (const s of [1, 2, 3]) {
    base.push({ id: s, parent: CORE, depth: 1, subject: s })
    for (let a = 0; a < 3; a++) base.push({ id: s * 10 + a, parent: s, depth: 2, subject: s })
  }
  const pos = layoutAll({ nodes: base, links: [] })
  const under99 = new Set([1, 10, 11, 12])
  const nodes: LNode[] = [
    ...base.map(n => (under99.has(n.id) ? { ...n, parent: n.id === 1 ? 99 : n.parent, depth: n.depth + 1, subject: 99 } : n)),
    { id: 99, parent: CORE, depth: 1, subject: 99 },
    { id: 98, parent: 10, depth: 4, subject: 99 },
  ]
  const res = insert({ nodes, links: [] }, pos)
  const d = displacement(pos, res.pos)
  assert.equal(d.moved, 0, `${d.moved} placed nodes moved (max ${d.max.toFixed(0)} units)`)
  assert.ok(res.pos.has(99) && res.pos.has(98))
  assert.equal(res.stats.subtrees, 2, '99 and 98 are placed as subtrees of their own')
  assert.ok(res.stats.minClearance >= 0, `clearance ${res.stats.minClearance}`)
})

test('layoutAll on the 2k set takes <= 30 ms (median of 7)', t => {
  const lib = toLibrary(makeStress())
  assert.ok(lib.nodes.length >= 1990, `${lib.nodes.length} nodes`)
  layoutAll(lib)
  const ms: number[] = []
  for (let i = 0; i < 7; i++) {
    const t0 = performance.now()
    layoutAll(lib)
    ms.push(performance.now() - t0)
  }
  ms.sort((a, b) => a - b)
  t.diagnostic(`layoutAll ${lib.nodes.length} nodes, ${lib.links.length} links: median ${ms[3].toFixed(1)} ms`)
  assert.ok(ms[3] <= 30, `median ${ms[3].toFixed(1)} ms`)
})
