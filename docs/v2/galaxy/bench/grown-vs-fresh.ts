import { grow } from '../src/grow.ts'
import { bbox, crossLinkLength, displacement, layoutAll, overlaps } from '../src/layout.ts'
const g = grow()
const fresh = layoutAll(g.lib, { useLinks: true }).pos
const d = displacement(g.pos, fresh)
for (const [name, pos] of [['incremental (grown)', g.pos], ['fresh relayout', fresh]] as const) {
  const b = bbox(pos)
  console.log(name.padEnd(20), JSON.stringify({ nodes: g.lib.nodes.length, crossLen: Math.round(crossLinkLength(g.lib, pos)), overlaps: overlaps(g.lib, pos), w: Math.round(b.w), h: Math.round(b.h), area: Math.round((b.w * b.h) / 1e3) + 'k' }))
}
console.log('fresh relayout would move existing nodes:', JSON.stringify({ mean: Math.round(d.mean), max: Math.round(d.max), movedOver1: d.movedOver1 }))
