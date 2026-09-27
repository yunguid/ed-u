// Quality/time of the child-ordering search: exhaustive threshold vs swap local search.
import { makeLibrary, makeStress } from '../src/data.ts'
import { crossLinkLength, layoutAll, setExhaustiveMax } from '../src/layout.ts'
for (const [name, lib] of [['lib', makeLibrary()], ['stress', makeStress()], ['huge', makeStress(11, true)]] as const) {
  const row: string[] = []
  for (const k of [7, 5, 3, 1]) {
    setExhaustiveMax(k)
    layoutAll(lib, { useLinks: true })
    const t = performance.now()
    const { pos } = layoutAll(lib, { useLinks: true })
    row.push(`exh<=${k}: ${(performance.now() - t).toFixed(0)}ms len=${Math.round(crossLinkLength(lib, pos))}`)
  }
  const plain = crossLinkLength(lib, layoutAll(lib, { useLinks: false }).pos)
  console.log(name.padEnd(7), row.join(' | '), `| no-order len=${Math.round(plain)}`)
}
