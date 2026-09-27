// Adversarial growth: does incremental insertion stay stable and compact when a region fills up?
import { makeLibrary, newChildren, newSubject, type Library } from '../src/data.ts'
import { displacement, insert, layoutAll, overlaps, type Positions } from '../src/layout.ts'
import { writeFileSync } from 'node:fs'

const merge = (a: Library, b: Library): Library => ({ nodes: [...a.nodes, ...b.nodes], links: [...a.links, ...b.links] })
function run(label: string, steps: (lib: Library) => Library, n: number) {
  let lib = makeLibrary()
  const pos0 = layoutAll(lib, { useLinks: true }).pos
  let pos: Positions = pos0
  let fallbacks = 0
  const stretch: number[] = []
  let worstDisp = 0
  for (let i = 0; i < n; i++) {
    const add = steps(lib)
    const before = pos
    lib = merge(lib, add)
    const r = insert(lib, pos)
    if (r.stats.fallbackRelax) fallbacks++
    worstDisp = Math.max(worstDisp, displacement(before, r.pos).max)
    pos = r.pos
    // stretch: distance new node -> parent, relative to the median distance of that parent's older children
    for (const nn of add.nodes) {
      if (!nn.parent || !before.has(nn.parent)) continue
      const p = pos.get(nn.parent)!
      const sib = lib.nodes.filter(m => m.parent === nn.parent && before.has(m.id)).map(m => Math.hypot(before.get(m.id)!.x - p.x, before.get(m.id)!.y - p.y)).sort((a, b) => a - b)
      if (!sib.length) continue
      const q = pos.get(nn.id)!
      stretch.push(Math.hypot(q.x - p.x, q.y - p.y) / sib[Math.floor(sib.length / 2)])
    }
  }
  stretch.sort((a, b) => a - b)
  const d = displacement(pos0, pos)
  const ov = overlaps(lib, pos)
  console.log(label.padEnd(44), JSON.stringify({ inserts: n, nodes: lib.nodes.length, fallbacks, cumMeanDisp: +d.mean.toFixed(2), cumMaxDisp: +d.max.toFixed(1), worstSingleInsertMax: +worstDisp.toFixed(1), overlaps: ov, stretchMedian: +(stretch[Math.floor(stretch.length / 2)] ?? 0).toFixed(2), stretchMax: +(stretch[stretch.length - 1] ?? 0).toFixed(2) }))
  return { lib, pos }
}
run('30 topics into one area, one at a time', lib => newChildren(lib, 's0a0', 1, 'Topic'), 30)
let t = 0
run('expand all 6 topics of one area (8 each)', lib => newChildren(lib, `s1a0t${t++}`, 8, 'Concept'), 6)
let k = 0
const g = run('8 new subjects in a row', lib => { const s = newSubject(lib, k++); return s }, 8)
writeFileSync(new URL('../results/grown.json', import.meta.url), JSON.stringify({ nodes: g.lib.nodes, links: g.lib.links, pos: [...g.pos] }))
