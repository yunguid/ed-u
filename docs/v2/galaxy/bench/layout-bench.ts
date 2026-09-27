// node bench/layout-bench.ts  -> layout time, quality, and insert displacement (pure layout, no rendering)
import { makeLibrary, makeStress, newArea, newChildren, newSubject, rng, type Library } from '../src/data.ts'
import { crossLinkLength, displacement, insert, layoutAll, overlaps, bbox, type Positions } from '../src/layout.ts'

const merge = (a: Library, b: Library): Library => ({ nodes: [...a.nodes, ...b.nodes], links: [...a.links, ...b.links] })
const med = (xs: number[]) => xs.slice().sort((a, b) => a - b)[Math.floor(xs.length / 2)]
const f = (x: number, d = 1) => x.toFixed(d)
const out: Record<string, unknown> = {}

for (const [name, lib] of [['lib', makeLibrary()], ['stress', makeStress()]] as const) {
  console.log(`\n=== ${name}: ${lib.nodes.length} nodes, ${lib.links.length} cross-links, ${lib.nodes.filter(n => n.depth === 1).length} subjects`)
  const variants = { plain: { useLinks: false }, links: { useLinks: true }, 'links+relax': { useLinks: true, relax: true } }
  const base: Record<string, Positions> = {}
  for (const [v, o] of Object.entries(variants)) {
    const times: number[] = []
    let r = layoutAll(lib, o)
    for (let i = 0; i < 7; i++) {
      r = layoutAll(lib, o)
      times.push(r.stats.totalMs)
    }
    base[v] = r.pos
    const ov = overlaps(lib, r.pos)
    const bb = bbox(r.pos)
    const row = { ms: +f(med(times)), seedMs: +f(r.stats.seedMs), relaxMs: +f(r.stats.relaxMs), crossLen: Math.round(crossLinkLength(lib, r.pos)), overlapSame: ov.same, overlapCross: ov.cross, w: Math.round(bb.w), h: Math.round(bb.h) }
    console.log(v.padEnd(12), JSON.stringify(row))
    out[`${name}.layout.${v}`] = row
  }
  const moveRelax = displacement(base.links, base['links+relax'])
  console.log('relax moves nodes vs seed:', JSON.stringify({ mean: f(moveRelax.mean), p95: f(moveRelax.p95), max: f(moveRelax.max) }))

  // insert scenarios on the link-ordered seed (the recommended base)
  const pos0 = base.links
  const s1 = lib.nodes.find(n => n.depth === 1 && n.id === 's2')!.id
  const area = 's0a0'
  const topic = lib.nodes.find(n => n.depth === 3 && n.id.startsWith('s1a3'))!.id
  const scen: [string, Library][] = [
    ['new subject (31 nodes, 4 links)', newSubject(lib)],
    ['new area under subject (7 nodes)', newArea(lib, s1)],
    ['new topic under area (1 node)', newChildren(lib, area, 1, 'Topic')],
    ['expand topic -> 6 concepts', newChildren(lib, topic, 6, 'Concept')],
  ]
  for (const [label, add] of scen) {
    const full = merge(lib, add)
    const inc = insert(full, pos0)
    const d = displacement(pos0, inc.pos)
    const ov0 = overlaps(lib, pos0)
    const ov = overlaps(full, inc.pos)
    const rel = insert(full, pos0, { relaxAlways: true })
    const dr = displacement(pos0, rel.pos)
    const ovr = overlaps(full, rel.pos)
    const re = layoutAll(full, { useLinks: true })
    const dre = displacement(pos0, re.pos)
    // distance of new nodes to their parent, relative to typical sibling distance
    const row = {
      incremental: { ms: +f(inc.stats.ms), cand: inc.stats.candidates, fallback: inc.stats.fallbackRelax, mean: +f(d.mean, 2), max: +f(d.max, 2), moved: d.movedOver1, newOverlaps: ov.same + ov.cross - ov0.same - ov0.cross, minClear: +f(inc.stats.minClearance) },
      incrementalPlusLocalRelax: { mean: +f(dr.mean, 2), p95: +f(dr.p95, 1), max: +f(dr.max, 1), moved: dr.movedOver1, newOverlaps: ovr.same + ovr.cross - ov0.same - ov0.cross },
      fullRecompute: { ms: +f(re.stats.totalMs), mean: +f(dre.mean, 1), p95: +f(dre.p95, 1), max: +f(dre.max, 1), moved: dre.movedOver1 },
    }
    console.log(`\n[${label}]`)
    for (const [k, v] of Object.entries(row)) console.log('  ', k.padEnd(26), JSON.stringify(v))
    out[`${name}.insert.${label}`] = row
  }

  // 25 sequential random inserts (drift)
  const r = rng(5)
  let cur = lib
  let pos = pos0
  let fallbacks = 0
  const incMs: number[] = []
  for (let i = 0; i < 25; i++) {
    const kind = r()
    let add: Library
    if (kind < 0.15) add = newArea(cur, `s${Math.floor(r() * 8)}`, 4 + Math.floor(r() * 4))
    else if (kind < 0.55) {
      const areas = cur.nodes.filter(n => n.depth === 2)
      add = newChildren(cur, areas[Math.floor(r() * areas.length)].id, 1 + Math.floor(r() * 3), 'Topic')
    } else {
      const ts = cur.nodes.filter(n => n.depth === 3 && !cur.nodes.some(m => m.parent === n.id))
      add = newChildren(cur, ts[Math.floor(r() * ts.length)].id, 3 + Math.floor(r() * 5), 'Concept')
    }
    cur = merge(cur, add)
    const res = insert(cur, pos)
    if (res.stats.fallbackRelax) fallbacks++
    incMs.push(res.stats.ms)
    pos = res.pos
  }
  const drift = displacement(pos0, pos)
  const ovEnd = overlaps(cur, pos)
  const reEnd = displacement(pos0, layoutAll(cur, { useLinks: true }).pos)
  const row = { inserts: 25, addedNodes: cur.nodes.length - lib.nodes.length, fallbacks, medianInsertMs: +f(med(incMs)), maxInsertMs: +f(Math.max(...incMs)), driftMean: +f(drift.mean, 2), driftMax: +f(drift.max, 1), moved: drift.movedOver1, overlapsEnd: ovEnd, fullRecomputeMean: +f(reEnd.mean, 1), fullRecomputeMax: +f(reEnd.max, 1) }
  console.log('\n[25 sequential inserts]', JSON.stringify(row))
  out[`${name}.sequence`] = row
}
import { writeFileSync } from 'node:fs'
writeFileSync(new URL('../results/layout-bench.json', import.meta.url), JSON.stringify(out, null, 1))
