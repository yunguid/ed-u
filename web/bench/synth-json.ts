// node bench/synth-json.ts <lib|stress|200>  -> a synthetic library as /api/graph JSON on stdout (for bench/seed.py)
import { makeLibrary, makeStress } from './synth.ts'

const set = process.argv[2]
const g = set === 'stress' ? makeStress() : makeLibrary()
if (set === '200') {
  // the first 200 nodes in creation order: 4 whole subjects and the start of a fifth (parents precede children)
  const keep = new Set(g.nodes.slice(0, 200).map(n => n.id))
  g.nodes = g.nodes.filter(n => keep.has(n.id))
  g.links = g.links.filter(l => keep.has(l.src_id) && keep.has(l.dst_id))
} else if (set !== 'lib' && set !== 'stress') throw new Error(`unknown set ${set}; use lib, stress or 200`)
process.stdout.write(JSON.stringify(g))
