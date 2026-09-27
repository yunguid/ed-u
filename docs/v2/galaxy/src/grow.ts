// The adversarial growth sequence from bench/adversarial.ts, reusable in the browser (?set=grown / ?set=grownfresh).
import { makeLibrary, newChildren, newSubject, type Library } from './data.ts'
import { insert, layoutAll, type Positions } from './layout.ts'

const merge = (a: Library, b: Library): Library => ({ nodes: [...a.nodes, ...b.nodes], links: [...a.links, ...b.links] })

export function grow(): { lib: Library; pos: Positions } {
  let lib = makeLibrary()
  let pos = layoutAll(lib, { useLinks: true }).pos
  const step = (add: Library) => {
    lib = merge(lib, add)
    pos = insert(lib, pos).pos
  }
  for (let i = 0; i < 30; i++) step(newChildren(lib, 's0a0', 1, 'Topic'))
  for (let t = 0; t < 6; t++) step(newChildren(lib, `s1a0t${t}`, 8, 'Concept'))
  for (let k = 0; k < 8; k++) step(newSubject(lib, k))
  return { lib, pos }
}
