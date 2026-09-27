// Synthesis check: can the galaxy track's insert() re-place subjects that an umbrella adopted (positions cleared
// by the store on move), and nodes deeper than the prototype's depth-4 concepts? Runs the galaxy code unchanged.
import { makeLibrary, makeStress, newChildren, type GNode, type Library } from '../galaxy/src/data.ts'
import { displacement, insert, layoutAll, overlaps, type Positions } from '../galaxy/src/layout.ts'

function umbrella(lib: Library, subjectIds: string[]): { lib: Library; moved: Set<string> } {
  const kids = new Map<string, string[]>()
  for (const n of lib.nodes) if (n.parent) kids.set(n.parent, [...(kids.get(n.parent) ?? []), n.id])
  const moved = new Set<string>()
  const walk = (id: string) => { moved.add(id); for (const k of kids.get(id) ?? []) walk(k) }
  subjectIds.forEach(walk)
  const hue = lib.nodes.find(n => n.id === subjectIds[0])!.subject
  const nodes: GNode[] = lib.nodes.map(n => moved.has(n.id)
    ? { ...n, depth: n.depth + 1, subject: hue, parent: subjectIds.includes(n.id) ? 'U' : n.parent }
    : n)
  nodes.push({ id: 'U', title: 'Umbrella', parent: 'root', depth: 1, subject: hue, state: 'not_ready' })
  return { lib: { nodes, links: lib.links }, moved }
}

for (const [name, lib0, subs] of [['lib', makeLibrary(), ['s1', 's4']], ['stress', makeStress(), ['s2', 's5', 's7']]] as const) {
  const pos0 = layoutAll(lib0, { useLinks: true }).pos
  const { lib, moved } = umbrella(lib0, [...subs])
  const kept: Positions = new Map([...pos0].filter(([id]) => !moved.has(id)))
  const t = performance.now()
  const r = insert(lib, kept)
  const unmovedDisp = displacement(kept, new Map([...r.pos].filter(([id]) => kept.has(id))))
  const placed = lib.nodes.every(n => r.pos.has(n.id))
  console.log(name.padEnd(7), JSON.stringify({ nodes: lib.nodes.length, replaced: moved.size + 1, ms: +(performance.now() - t).toFixed(1),
    allPlaced: placed, fallback: r.stats.fallbackRelax, unmovedMaxDisp: unmovedDisp.max, overlaps: overlaps(lib, r.pos) }))
}

// Depth: chain expands from a topic down to depth 8 (root 0 .. level-7 node), 6 children per expand.
let lib = makeLibrary()
let pos = layoutAll(lib, { useLinks: true }).pos
let parent = 's0a0t0'
let worst = 0, fallbacks = 0
for (let d = 4; d <= 8; d++) {
  const add = newChildren(lib, parent, 6, `D${d}`)
  const before = pos
  lib = { nodes: [...lib.nodes, ...add.nodes], links: lib.links }
  const r = insert(lib, pos)
  if (r.stats.fallbackRelax) fallbacks++
  worst = Math.max(worst, displacement(before, r.pos).max)
  pos = r.pos
  parent = add.nodes[0].id
}
console.log('depth-8', JSON.stringify({ maxDepth: Math.max(...lib.nodes.map(n => n.depth)), fallbacks, worstDisp: worst, overlaps: overlaps(lib, pos) }))
