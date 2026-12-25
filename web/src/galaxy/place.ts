// The client placement loop's pure core: after a graph refetch, which nodes need galaxy positions, where they go, where
// their spawn starts, and which subjects need a colour. GalaxyView stores the result with POST /api/layout.
import type { Graph, GraphNode, Position } from '../api.ts'
import { assignHues, CORE, insert, layoutAll, type Library, type LNode, type Positions, type XY } from './layout.ts'

/**
 * A position this tab placed and sent to POST /api/layout. stored: the POST answered with it (the server has it);
 * until then it is in flight. hue: set for subjects only.
 */
export type Placed = { x: number; y: number; hue: number | null; stored: boolean }

/** Record rows sent to POST /api/layout: in flight until `answered`. */
export function sent(ours: Map<number, Placed>, rows: Position[]) {
  for (const r of rows) ours.set(r.id, { x: r.x, y: r.y, hue: r.hue ?? null, stored: false })
}

/**
 * Record the rows POST /api/layout stored (insert-only, so rows another tab stored first win). True when they differ
 * from what this tab sent, so the galaxy redraws with them.
 */
export function answered(ours: Map<number, Placed>, rows: Required<Position>[]): boolean {
  let differ = false
  for (const s of rows) {
    const mine = ours.get(s.id)
    if (mine && (mine.x !== s.x || mine.y !== s.y || (mine.hue !== null && mine.hue !== s.hue))) differ = true
    ours.set(s.id, { x: s.x, y: s.y, hue: s.hue, stored: true })
  }
  return differ
}

/**
 * Forget what a new graph settles. Once the server has stored a position, the graph is the truth for it: it shows the
 * position, or a move since (an umbrella, its undo, a new parent) cleared it and the node is placed again. A position
 * still in flight is kept until a graph shows it stored (a subject with its hue), so a graph read before the POST
 * landed does not place it a second time.
 */
export function settle(ours: Map<number, Placed>, g: Graph) {
  const byId = new Map(g.nodes.map(n => [n.id, n]))
  for (const [id, mine] of ours) {
    const n = byId.get(id)
    if (!n || mine.stored || (n.x !== null && (n.parent_id !== null || n.hue !== null))) ours.delete(id)
  }
}

/** Extra delay per level below the shallowest new node, so a branch unfolds from its root. */
export const SPAWN_LEVEL_MS = 160

/** Id of each node's top-level ancestor (itself for a subject). */
export function subjectOf(g: Graph): Map<number, number> {
  const byId = new Map(g.nodes.map(n => [n.id, n]))
  const out = new Map<number, number>()
  const find = (n: GraphNode): number => {
    const hit = out.get(n.id)
    if (hit !== undefined) return hit
    const s = n.parent_id === null ? n.id : find(byId.get(n.parent_id)!)
    out.set(n.id, s)
    return s
  }
  for (const n of g.nodes) find(n)
  return out
}

/** The galaxy's library: galaxy depth = store depth + 1, every subject under the virtual core, links by endpoints. */
export function toLibrary(g: Graph): Library {
  const subject = subjectOf(g)
  return {
    nodes: [
      { id: CORE, parent: null, depth: 0, subject: -1 },
      ...g.nodes.map(n => ({ id: n.id, parent: n.parent_id ?? CORE, depth: n.depth + 1, subject: subject.get(n.id)! })),
    ],
    links: g.links.map(l => ({ a: l.src_id, b: l.dst_id })),
  }
}

/** Positions for every node of `lib`: a full layout while only the core is placed, else an insert around `fixed`. */
function placeMissing(lib: Library, fixed: Positions): Positions {
  return fixed.size === 1 ? layoutAll(lib) : insert(lib, fixed).pos
}

export type Growth = {
  lib: Library
  /** Every node's position, and the core's at the origin. */
  pos: Positions
  /** Nodes placed now (new, or re-placed after a move cleared them), parents before children. */
  placed: number[]
  /** Where each placed node's spawn starts (its old drawn position after a move, else its nearest placed ancestor)... */
  from: Map<number, XY>
  /** ...and after how many ms. */
  delay: Map<number, number>
  /** Placed nodes that were drawn before (a moved subtree): they fly from their old place instead of spawning. */
  moved: Set<number>
  /** Every subject's colour index. */
  subjectHue: Map<number, number>
  /** What to send to POST /api/layout: the placed nodes, and every subject that had no colour. */
  rows: Position[]
}

/**
 * Positions for a graph refetch. Stored positions win; `ours` fills in what this tab placed and the graph does not
 * show yet. If nothing is placed, the whole library is laid out (layoutAll); otherwise the missing nodes are inserted
 * without moving anything (insert). `shown` is where each node is drawn now, so a moved subtree animates from there.
 */
export function grow(g: Graph, ours: Map<number, Placed>, shown: Positions): Growth {
  const lib = toLibrary(g)
  const fixed: Positions = new Map([[CORE, { x: 0, y: 0 }]])
  for (const n of g.nodes) {
    const mine = ours.get(n.id)
    if (n.x !== null && n.y !== null) fixed.set(n.id, { x: n.x, y: n.y })
    else if (mine) fixed.set(n.id, { x: mine.x, y: mine.y })
  }
  const missing = g.nodes.filter(n => !fixed.has(n.id)).sort((a, b) => a.depth - b.depth)
  const pos = missing.length ? placeMissing(lib, fixed) : fixed

  const byId = new Map(g.nodes.map(n => [n.id, n]))
  const from = new Map<number, XY>()
  const delay = new Map<number, number>()
  const moved = new Set<number>()
  const top = Math.min(...missing.filter(n => !shown.has(n.id)).map(n => n.depth))
  for (const n of missing) {
    const old = shown.get(n.id)
    if (old) {
      from.set(n.id, old)
      delay.set(n.id, 0)
      moved.add(n.id)
      continue
    }
    let a = n.parent_id
    while (a !== null && !fixed.has(a)) a = byId.get(a)!.parent_id
    from.set(n.id, fixed.get(a ?? CORE)!)
    delay.set(n.id, (n.depth - top) * SPAWN_LEVEL_MS)
  }

  const kids = new Map<number, GraphNode[]>()
  for (const n of g.nodes)
    if (n.parent_id !== null) {
      let arr = kids.get(n.parent_id)
      if (!arr) {
        arr = []
        kids.set(n.parent_id, arr)
      }
      arr.push(n)
    }
  /** An umbrella's children are former subjects that keep their stored hue: the largest one's colour carries over. */
  const inherited = (s: GraphNode): number | null => {
    let best: GraphNode | null = null
    for (const k of kids.get(s.id) ?? []) if (k.hue !== null && (!best || k.rollup.total > best.rollup.total)) best = k
    return best ? best.hue : null
  }
  const subjects = g.nodes.filter(n => n.parent_id === null)
  const stored = new Map(subjects.map(s => [s.id, s.hue ?? ours.get(s.id)?.hue ?? null]))
  const fresh = assignHues(
    subjects.map(s => {
      const p = pos.get(s.id)!
      const hue = stored.get(s.id) ?? null
      return { id: s.id, x: p.x, y: p.y, hue, inherit: hue === null ? inherited(s) : null }
    }),
  )
  const subjectHue = new Map(subjects.map(s => [s.id, stored.get(s.id) ?? fresh.get(s.id)!]))

  const placed = missing.map(n => n.id)
  const rows: Position[] = placed.map(id => {
    const p = pos.get(id)!
    return fresh.has(id) ? { id, x: p.x, y: p.y, hue: fresh.get(id)! } : { id, x: p.x, y: p.y }
  })
  const now = new Set(placed)
  for (const [id, hue] of fresh) if (!now.has(id)) rows.push({ id, ...pos.get(id)!, hue })
  return { lib, pos, placed, from, delay, moved, subjectHue, rows }
}

/**
 * Children per level of the branch a ghost stands for, from the placement runs (docs/v2/placement/runs): a new node
 * under the core (a new subject, or an umbrella's own new areas) 1 + 7 + 28 (measured 36-45 nodes, 1 + 6..8 + 29..36),
 * one under any other node 1 + 5 + 15 (attach: 22-28 nodes, 1 + 5..6 + 16..21).
 */
const GHOST_SUBJECT = [7, 4]
const GHOST_BRANCH = [5, 3]

/**
 * Where a placement's ghost star goes: where its branch root would be inserted now, the branch modelled by a stub of
 * typical size under the anchor (the core when null). An umbrella's root also takes the subjects it adopts, placed
 * again with it as the store's move makes the galaxy do. Null when the anchor is not in the library (deleted since the
 * placement started).
 */
export function ghostSpot(lib: Library, pos: Positions, anchorId: number | null, umbrellaChildIds: number[]): XY | null {
  const parent = lib.nodes.find(n => n.id === (anchorId ?? CORE))
  if (!parent || !pos.has(parent.id)) return null
  const GHOST = -1
  const subject = parent.id === CORE ? GHOST : parent.subject
  const kids = new Map<number, LNode[]>()
  for (const n of lib.nodes)
    if (n.parent !== null) {
      let arr = kids.get(n.parent)
      if (!arr) {
        arr = []
        kids.set(n.parent, arr)
      }
      arr.push(n)
    }
  const adopt = new Set(umbrellaChildIds)
  const moved = new Map<number, LNode>()
  const move = (n: LNode) => {
    moved.set(n.id, { ...n, parent: adopt.has(n.id) ? GHOST : n.parent, depth: n.depth + 1, subject })
    for (const k of kids.get(n.id) ?? []) move(k)
  }
  for (const k of kids.get(parent.id) ?? []) if (adopt.has(k.id)) move(k)
  const stub: LNode[] = [{ id: GHOST, parent: parent.id, depth: parent.depth + 1, subject }]
  let next = GHOST
  const branch = (id: number, depth: number, levels: number[]) => {
    for (let i = 0; levels.length && i < levels[0]; i++) {
      stub.push({ id: --next, parent: id, depth, subject })
      branch(next, depth + 1, levels.slice(1))
    }
  }
  branch(GHOST, parent.depth + 2, parent.id === CORE ? GHOST_SUBJECT : GHOST_BRANCH)
  const fixed = new Map(pos)
  for (const id of moved.keys()) fixed.delete(id)
  const nodes = [...lib.nodes.filter(n => !moved.has(n.id)), ...moved.values(), ...stub]
  return placeMissing({ nodes, links: lib.links }, fixed).get(GHOST)!
}
