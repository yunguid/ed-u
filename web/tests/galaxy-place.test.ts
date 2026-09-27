import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Graph, GraphNode } from '../src/api.ts'
import type { Positions } from '../src/galaxy/layout.ts'
import { answered, ghostSpot, grow, sent, settle, SPAWN_LEVEL_MS, toLibrary, type Growth, type Placed } from '../src/galaxy/place.ts'
import { hexRgb, HUES } from '../src/galaxy/scene.ts'
import { derive, displacement, makeLibrary, makeStress, node, overlaps, withArea, withChildren, withSubject } from '../bench/synth.ts'

/** What POST /api/layout does: fill x, y and hue only where empty (insert-only, store.place_positions). */
function store(g: Graph, growth: Growth): Graph {
  const rows = new Map(growth.rows.map(r => [r.id, r]))
  return {
    nodes: g.nodes.map(n => {
      const r = rows.get(n.id)
      return r ? { ...n, x: n.x ?? r.x, y: n.y ?? r.y, hue: n.hue ?? r.hue ?? null } : n
    }),
    links: g.links,
  }
}

/** Load a graph in a fresh tab and store what it placed. */
function placed(g: Graph): Graph {
  return store(g, grow(g, new Map(), new Map()))
}

/** Hue angle (degrees) of a #rrggbb colour. */
function hueOf(hex: string): number {
  const [r, g, b] = hexRgb(hex).map(v => v / 255)
  const max = Math.max(r, g, b)
  const d = max - Math.min(r, g, b)
  const h = max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4
  return h * 60
}

const stored = (g: Graph): Positions => new Map(g.nodes.filter(n => n.x !== null).map(n => [n.id, { x: n.x!, y: n.y! }]))
const subjects = (g: Graph) => g.nodes.filter(n => n.parent_id === null)

test('a first load lays out and stores every node, with distinct hues for up to 8 subjects', () => {
  const g = makeLibrary()
  const growth = grow(g, new Map(), new Map())
  assert.equal(growth.placed.length, g.nodes.length)
  assert.deepEqual(new Set(growth.rows.map(r => r.id)), new Set(g.nodes.map(n => n.id)))
  const hues = subjects(g).map(s => growth.rows.find(r => r.id === s.id)!.hue)
  assert.equal(new Set(hues).size, 8)
  assert.ok(hues.every(h => typeof h === 'number' && h >= 0 && h < 8), 'the 8 base hues first')
  // neighbours on the subject ring are drawn >= 60 degrees of hue apart
  const ring = subjects(g).sort((a, b) => Math.atan2(growth.pos.get(a.id)!.y, growth.pos.get(a.id)!.x) - Math.atan2(growth.pos.get(b.id)!.y, growth.pos.get(b.id)!.x))
  ring.forEach((s, i) => {
    const t = ring[(i + 1) % ring.length]
    const d = Math.abs(hueOf(HUES[growth.subjectHue.get(s.id)!]) - hueOf(HUES[growth.subjectHue.get(t.id)!]))
    assert.ok(Math.min(d, 360 - d) >= 60, `${s.title} and ${t.title} are neighbours ${Math.min(d, 360 - d).toFixed(0)} deg of hue apart`)
  })
  assert.ok(growth.rows.filter(r => !subjects(g).some(s => s.id === r.id)).every(r => r.hue === undefined), 'only subjects carry a hue')
})

test('a reload places nothing and draws every node exactly where it is stored', () => {
  const g = placed(makeStress())
  const growth = grow(g, new Map(), new Map())
  assert.deepEqual(growth.placed, [])
  assert.deepEqual(growth.rows, [])
  for (const n of g.nodes) assert.deepEqual(growth.pos.get(n.id), { x: n.x, y: n.y })
})

test('positions sent but not yet in the graph are not placed a second time', () => {
  const g = withSubject(placed(makeLibrary()))
  const first = grow(g, new Map(), new Map())
  assert.equal(first.placed.length, 31)
  const ours = new Map<number, Placed>()
  sent(ours, first.rows)
  // a graph read before the POST landed: the same library, still without the new positions
  settle(ours, structuredClone(g))
  const again = grow(g, ours, first.pos)
  assert.deepEqual(again.placed, [])
  assert.deepEqual(again.rows, [])
  assert.equal(displacement(first.pos, again.pos).moved, 0)
})

/**
 * A tab's placement loop, as GalaxyView runs it on each graph refetch: settle, grow, send the rows, the server stores
 * them (insert-only), the answer is recorded. Returns what the tab drew and the server's graph afterwards.
 */
function tab() {
  const ours = new Map<number, Placed>()
  let shown: Positions = new Map()
  return (server: Graph) => {
    settle(ours, server)
    const growth = grow(server, ours, shown)
    shown = growth.pos
    if (!growth.rows.length) return { growth, server }
    sent(ours, growth.rows)
    const after = store(server, growth)
    const byId = new Map(after.nodes.map(n => [n.id, n]))
    answered(ours, growth.rows.map(r => ({ id: r.id, x: byId.get(r.id)!.x!, y: byId.get(r.id)!.y!, hue: byId.get(r.id)!.hue })))
    return { growth, server: after }
  }
}

/** The store's undo of `umbrella`: the adopted subjects go back to the top level (their subtrees' x, y cleared), U goes. */
function undoUmbrella(g: Graph, u: number, ids: number[], moved: Set<number>): Graph {
  const nodes = g.nodes.filter(n => n.id !== u).map(n => (moved.has(n.id) ? { ...n, x: null, y: null, parent_id: ids.includes(n.id) ? null : n.parent_id } : n))
  return derive({ nodes, links: g.links })
}

test('an umbrella and its undo: the undone subtrees are placed and stored again, and a reload draws them in place', () => {
  const load = tab()
  const s0 = placed(makeLibrary())
  assert.deepEqual(load(s0).growth.placed, [])
  const adopted = [subjects(s0)[1].id, subjects(s0)[4].id]
  const { g: s1, moved, u } = umbrella(s0, adopted)
  const applied = load(s1)
  assert.deepEqual(new Set(applied.growth.placed), new Set([...moved, u]))

  // Undo, with no refetch after the umbrella's positions were stored
  const s2 = undoUmbrella(applied.server, u, adopted, moved)
  const undone = load(s2)
  assert.deepEqual(new Set(undone.growth.placed), moved, 'every node the undo cleared is placed again')
  assert.deepEqual(new Set(undone.growth.rows.map(r => r.id)), moved, '...and sent to the server')
  assert.equal(undone.server.nodes.filter(n => n.x === null).length, 0, 'the server stores every position')
  assert.deepEqual(overlaps(toLibrary(s2), undone.growth.pos), { same: 0, cross: 0 })

  const reload = grow(undone.server, new Map(), new Map())
  assert.deepEqual(reload.placed, [])
  assert.equal(displacement(undone.growth.pos, reload.pos).moved, 0, 'a reload draws every node where this tab drew it')
})

test('a new subject spawns from the core level by level, keeps everything else, and takes an unused hue', () => {
  const g0 = placed(makeLibrary())
  const g = withSubject(g0)
  const growth = grow(g, new Map(), stored(g0))
  const fresh = g.nodes.filter(n => n.x === null)
  assert.deepEqual(new Set(growth.placed), new Set(fresh.map(n => n.id)))
  assert.equal(displacement(stored(g0), growth.pos).moved, 0)
  for (const n of fresh) {
    assert.deepEqual(growth.from.get(n.id), { x: 0, y: 0 }, 'from the nearest placed ancestor: the core')
    assert.equal(growth.delay.get(n.id), n.depth * SPAWN_LEVEL_MS)
  }
  assert.equal(growth.moved.size, 0)
  const s = subjects(g).find(n => n.x === null)!
  const hue = growth.rows.find(r => r.id === s.id)!.hue!
  assert.ok(!subjects(g0).some(o => o.hue === hue), `hue ${hue} is not used by another subject`)
  assert.deepEqual(overlaps(toLibrary(g), growth.pos), { same: 0, cross: 0 })
})

test('an expand spawns from the expanded node', () => {
  const g0 = placed(makeLibrary())
  const topic = g0.nodes.find(n => n.depth === 2)!
  const growth = grow(withChildren(g0, topic.id, 6, 'Concept'), new Map(), stored(g0))
  assert.equal(growth.placed.length, 6)
  for (const id of growth.placed) {
    assert.deepEqual(growth.from.get(id), { x: topic.x, y: topic.y })
    assert.equal(growth.delay.get(id), 0)
  }
})

/** The store's umbrella: a new subject U adopts `ids` (their subtrees move, x and y cleared, stored hues kept). */
function umbrella(g: Graph, ids: number[]): { g: Graph; moved: Set<number>; u: number } {
  const u = Math.max(...g.nodes.map(n => n.id)) + 1
  const kids = new Map<number, number[]>()
  for (const n of g.nodes) if (n.parent_id !== null) kids.set(n.parent_id, [...(kids.get(n.parent_id) ?? []), n.id])
  const moved = new Set<number>()
  const walk = (id: number) => {
    moved.add(id)
    for (const k of kids.get(id) ?? []) walk(k)
  }
  ids.forEach(walk)
  const U: GraphNode = { ...g.nodes[0], id: u, parent_id: null, title: 'Umbrella', x: null, y: null, hue: null, stage: 'new', lesson: null }
  const nodes = g.nodes.map(n => (moved.has(n.id) ? { ...n, x: null, y: null, parent_id: ids.includes(n.id) ? u : n.parent_id } : n))
  return { g: derive({ nodes: [...nodes, U], links: g.links }), moved, u }
}

const lib = makeLibrary()
for (const [name, g0, picks] of [
  // subject 4 gets a 7th area, so the two adopted subjects differ in size
  ['library, 2 of 8 subjects', withArea(lib, subjects(lib)[4].id, 6), [1, 4]],
  ['2k set, 3 of 12 subjects', makeStress(), [2, 5, 7]],
] as const) {
  test(`umbrella re-placement (${name}): unmoved nodes stay put, moved ones fly from their old place`, () => {
    const before = placed(g0)
    const adopted = picks.map(i => subjects(before)[i])
    const { g, moved, u } = umbrella(before, adopted.map(s => s.id))
    const growth = grow(g, new Map(), stored(before))
    assert.deepEqual(new Set(growth.placed), new Set([...moved, u]))
    assert.equal(displacement(stored(g), growth.pos).moved, 0, 'no unmoved node moves')
    assert.equal(growth.pos.size, g.nodes.length + 1)
    assert.deepEqual(overlaps(toLibrary(g), growth.pos), { same: 0, cross: 0 })
    for (const id of moved) {
      assert.ok(growth.moved.has(id))
      assert.deepEqual(growth.from.get(id), stored(before).get(id), 'animates from its old position')
    }
    // decision 22: the umbrella takes the colour of its largest adopted subject
    const largest = adopted.reduce((a, b) => (b.rollup.total > a.rollup.total ? b : a))
    assert.equal(growth.rows.find(r => r.id === u)!.hue, largest.hue)
    assert.equal(growth.subjectHue.get(u), largest.hue)
  })
}

/**
 * A placement's branch as the store creates it: a root under `parent` (a new subject for null) with `shape` children per
 * level; `adopt` are subjects (or siblings) the root takes over, as an umbrella does (their subtrees' x, y cleared).
 */
function placement(g: Graph, parent: number | null, shape: number[], adopt: number[] = []): { g: Graph; root: number } {
  let id = Math.max(0, ...g.nodes.map(n => n.id)) + 1
  const nodes = g.nodes.slice()
  const root = node(id++, nodes.find(n => n.id === parent) ?? null, 'Root')
  nodes.push(root)
  const branch = (p: GraphNode, levels: number[]) => {
    for (let i = 0; levels.length && i < levels[0]; i++) {
      const n = node(id++, p, 'Branch')
      nodes.push(n)
      branch(n, levels.slice(1))
    }
  }
  branch(root, shape)
  const moved = new Set<number>()
  const walk = (i: number) => {
    moved.add(i)
    for (const n of nodes) if (n.parent_id === i) walk(n.id)
  }
  adopt.forEach(walk)
  const out = nodes.map(n => (moved.has(n.id) ? { ...n, x: null, y: null, parent_id: adopt.includes(n.id) ? root.id : n.parent_id } : n))
  return { g: derive({ nodes: out, links: g.links }), root: root.id }
}

test('a ghost stands where its placement will land: a new subject, a branch, an umbrella', () => {
  // Shapes as the placement runs made them: new subjects 1 + 7 + 28..30, attach 1 + 5 + 15..17 (docs/v2/placement/runs).
  const g0 = placed(makeLibrary())
  const now = grow(g0, new Map(), new Map())
  const landed = (p: { g: Graph; root: number }) => grow(p.g, new Map(), stored(g0)).pos.get(p.root)

  assert.deepEqual(ghostSpot(now.lib, now.pos, null, []), landed(placement(g0, null, [7, 4])), 'a new subject')
  for (const anchor of [subjects(g0)[2], g0.nodes.find(n => n.depth === 1)!])
    assert.deepEqual(ghostSpot(now.lib, now.pos, anchor.id, []), landed(placement(g0, anchor.id, [5, 3])), `a branch under ${anchor.title}`)

  // the umbrella whose subjects' centroid is nearest the core: its root is placed on the subject ring, like any subject
  const subs = subjects(g0)
  const pairs = subs.flatMap((a, i) => subs.slice(i + 1).map(b => [a, b]))
  const [a, b] = pairs.reduce((best, p) => (Math.hypot(p[0].x! + p[1].x!, p[0].y! + p[1].y!) < Math.hypot(best[0].x! + best[1].x!, best[0].y! + best[1].y!) ? p : best))
  const umbrella = ghostSpot(now.lib, now.pos, null, [a.id, b.id])!
  assert.deepEqual(umbrella, landed(placement(g0, null, [7, 4], [a.id, b.id])), 'an umbrella: where its root lands')
  const ring = Math.min(...subs.map(s => Math.hypot(s.x!, s.y!)))
  assert.ok(Math.hypot(umbrella.x, umbrella.y) >= ring, `the umbrella ghost is ${Math.hypot(umbrella.x, umbrella.y).toFixed(0)} u from the core, inside the subject ring (${ring.toFixed(0)} u)`)

  assert.equal(ghostSpot(now.lib, now.pos, 99999, []), null, 'no ghost for an anchor that is gone')
  const empty = grow({ nodes: [], links: [] }, new Map(), new Map())
  const first = placement({ nodes: [], links: [] }, null, [7, 4])
  assert.deepEqual(ghostSpot(empty.lib, empty.pos, null, []), grow(first.g, new Map(), new Map()).pos.get(first.root), 'the first subject lands where its ghost stood')
})
