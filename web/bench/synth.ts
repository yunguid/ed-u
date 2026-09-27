// Synthetic libraries in the /api/graph shape (subjects -> areas -> topics -> concepts, plus soft links), and layout
// metrics. Deterministic (seeded), so the tests, the node benchmarks and the seeded server all see the same graph.
// Ported from the galaxy track's data.ts with numeric ids, v2 stages and store-valid links.
import { quadtree } from 'd3-quadtree'
import type { Graph, GraphLink, GraphNode, Stage } from '../src/api.ts'
import { GALAXY_GAP, RAD, rad, type Library, type Positions } from '../src/galaxy/layout.ts'

export function rng(seed: number) {
  let s = seed >>> 0
  return () => {
    s = (s + 0x6d2b79f5) >>> 0
    let t = s
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

// [subject, [area, [topics x6]] x6]
const CATALOG: [string, [string, string[]][]][] = [
  ['Mathematics', [
    ['Calculus', ['Limits', 'Derivatives', 'Chain Rule', 'Integrals', 'Taylor Series', 'Fundamental Theorem']],
    ['Linear Algebra', ['Vectors', 'Matrix Multiplication', 'Determinants', 'Eigenvalues', 'Change of Basis', 'Singular Value Decomposition']],
    ['Probability', ['Bayes’ Theorem', 'Random Variables', 'Expected Value', 'Normal Distribution', 'Central Limit Theorem', 'Markov Chains']],
    ['Number Theory', ['Primes', 'Modular Arithmetic', 'Euclid’s Algorithm', 'Fermat’s Little Theorem', 'RSA Mathematics', 'Continued Fractions']],
    ['Geometry', ['Euclid’s Axioms', 'Trigonometry', 'Conic Sections', 'Non-Euclidean Geometry', 'Delaunay Triangulation', 'Voronoi Diagrams']],
    ['Statistics', ['Hypothesis Testing', 'Regression', 'Confidence Intervals', 'Bootstrapping', 'Bayesian Inference', 'Experimental Design']],
  ]],
  ['Physics', [
    ['Mechanics', ['Newton’s Laws', 'Energy Conservation', 'Momentum', 'Rotational Motion', 'Orbits', 'Lagrangian Mechanics']],
    ['Electromagnetism', ['Electric Fields', 'Gauss’s Law', 'Circuits', 'Magnetism', 'Maxwell’s Equations', 'Light as a Wave']],
    ['Thermodynamics', ['Temperature', 'Entropy', 'Heat Engines', 'Ideal Gas Law', 'Phase Transitions', 'Statistical Mechanics']],
    ['Quantum Mechanics', ['Wave–Particle Duality', 'Schrödinger Equation', 'Uncertainty Principle', 'Spin', 'Entanglement', 'Tunneling']],
    ['Relativity', ['Special Relativity', 'Time Dilation', 'E = mc²', 'Spacetime Diagrams', 'General Relativity', 'Black Holes']],
    ['Waves & Optics', ['Interference', 'Diffraction', 'Refraction', 'Lenses', 'Fourier Analysis', 'Lasers']],
  ]],
  ['Computer Science', [
    ['Algorithms', ['Big-O Notation', 'Sorting', 'Graph Search', 'Dynamic Programming', 'Greedy Algorithms', 'Shortest Paths']],
    ['Data Structures', ['Arrays & Lists', 'Hash Tables', 'Trees', 'Heaps', 'Graphs', 'Tries']],
    ['Systems', ['Processes & Threads', 'Memory Hierarchy', 'File Systems', 'Networking', 'Concurrency', 'Virtual Memory']],
    ['Machine Learning', ['Gradient Descent', 'Neural Networks', 'Backpropagation', 'Transformers', 'Overfitting', 'Reinforcement Learning']],
    ['Cryptography', ['Hash Functions', 'Symmetric Ciphers', 'Public-Key Crypto', 'Digital Signatures', 'TLS', 'Zero-Knowledge Proofs']],
    ['Programming Languages', ['Types', 'Recursion', 'Closures', 'Garbage Collection', 'Compilers', 'Lambda Calculus']],
  ]],
  ['Biology', [
    ['Cell Biology', ['The Cell Membrane', 'Organelles', 'Mitosis', 'Meiosis', 'Cell Signaling', 'Apoptosis']],
    ['Genetics', ['DNA Structure', 'Transcription', 'Translation', 'Mendelian Inheritance', 'Mutations', 'CRISPR']],
    ['Evolution', ['Natural Selection', 'Genetic Drift', 'Speciation', 'Phylogenetic Trees', 'Sexual Selection', 'Evolutionary Game Theory']],
    ['Physiology', ['The Heart', 'Respiration', 'The Nervous System', 'Hormones', 'The Immune System', 'Digestion']],
    ['Ecology', ['Food Webs', 'Population Dynamics', 'Nutrient Cycles', 'Biomes', 'Symbiosis', 'Biodiversity']],
    ['Biochemistry', ['Proteins', 'Enzymes', 'Metabolism', 'ATP', 'Photosynthesis', 'Lipids']],
  ]],
  ['Economics & Finance', [
    ['Microeconomics', ['Supply & Demand', 'Elasticity', 'Market Structures', 'Game Theory', 'Externalities', 'Price Discrimination']],
    ['Macroeconomics', ['GDP', 'Inflation', 'Monetary Policy', 'Fiscal Policy', 'Unemployment', 'Exchange Rates']],
    ['Corporate Finance', ['Time Value of Money', 'Discounted Cash Flow', 'Capital Structure', 'WACC', 'Financial Statements', 'Valuation Multiples']],
    ['Private Equity', ['Fund Structure', 'Leveraged Buyouts', 'Due Diligence', 'Value Creation Plans', 'IRR & MOIC', 'Exits']],
    ['Markets & Investing', ['Stocks & Bonds', 'Diversification', 'Options', 'Efficient Markets', 'Index Funds', 'Risk & Return']],
    ['Personal Taxes', ['Tax Brackets', 'Deductions', 'Capital Gains', 'Retirement Accounts', 'Filing a Return', 'Estimated Payments']],
  ]],
  ['Cooking', [
    ['Knife Skills', ['Grip & Stance', 'Dicing an Onion', 'Julienne', 'Sharpening', 'Choosing Knives', 'Butchery Basics']],
    ['Heat & Technique', ['Searing', 'Braising', 'Roasting', 'Sous Vide', 'Emulsions', 'Deep Frying']],
    ['Food Science', ['Maillard Reaction', 'Salt & Osmosis', 'Gluten Development', 'Acid & Balance', 'Fermentation', 'Starch Gelatinization']],
    ['Baking', ['Bread Dough', 'Laminated Pastry', 'Cakes', 'Sourdough Starters', 'Custards', 'Pie Crust']],
    ['Sauces', ['Mother Sauces', 'Pan Sauces', 'Vinaigrettes', 'Stocks', 'Reductions', 'Mayonnaise']],
    ['World Cuisines', ['Italian', 'Japanese', 'Mexican', 'Indian', 'French', 'Thai']],
  ]],
  ['3D Printing & Making', [
    ['FDM Printing', ['Slicing', 'Bed Leveling', 'Filament Types', 'Supports', 'Print Speed & Quality', 'Multi-Material (AMS)']],
    ['CAD Modeling', ['Sketches & Constraints', 'Extrude & Revolve', 'Parametric Design', 'Tolerances & Fits', 'Assemblies', 'Mesh vs Solid']],
    ['Materials', ['PLA', 'PETG', 'TPU', 'ABS & ASA', 'Composites', 'Annealing']],
    ['Electronics', ['Ohm’s Law', 'Soldering', 'Microcontrollers', 'Sensors', 'Motors', 'Power Supplies']],
    ['Mechanical Design', ['Gears', 'Bearings', 'Fasteners', 'Stress & Strain', 'Living Hinges', 'Snap Fits']],
    ['Troubleshooting', ['Stringing', 'Warping', 'Layer Shifts', 'Under-Extrusion', 'Clogs', 'First-Layer Adhesion']],
  ]],
  ['History', [
    ['Ancient World', ['Mesopotamia', 'Ancient Egypt', 'Classical Greece', 'The Roman Republic', 'Han China', 'The Silk Road']],
    ['Medieval Era', ['Feudalism', 'The Byzantine Empire', 'The Islamic Golden Age', 'The Crusades', 'The Black Death', 'The Mongol Empire']],
    ['Early Modern', ['The Renaissance', 'The Reformation', 'Age of Exploration', 'The Scientific Revolution', 'The Enlightenment', 'The Printing Press']],
    ['Revolutions', ['The American Revolution', 'The French Revolution', 'The Industrial Revolution', 'The Russian Revolution', 'Haitian Revolution', '1848']],
    ['20th Century', ['World War I', 'The Great Depression', 'World War II', 'The Cold War', 'Decolonization', 'The Space Race']],
    ['History of Ideas', ['Scientific Method', 'Economic Thought', 'Political Philosophy', 'History of Mathematics', 'History of Computing', 'Evolution of Money']],
  ]],
]

// Cross-subject affinity: pairs of catalog subjects that plausibly link, weighted.
const AFFINITY: [number, number, number][] = [
  [0, 1, 5], [0, 2, 5], [0, 4, 3], [1, 2, 2], [1, 6, 2], [2, 4, 1], [3, 5, 3], [3, 1, 1], [7, 4, 2], [7, 0, 1], [7, 1, 1], [7, 2, 1], [6, 2, 2], [5, 1, 1],
]

/** A graph node as the server returns it before any lesson work: unplaced, no hue. */
export function node(id: number, parent: GraphNode | null, title: string, stage: Stage = 'new'): GraphNode {
  return {
    id,
    parent_id: parent ? parent.id : null,
    ord: 0,
    depth: parent ? parent.depth + 1 : 0,
    title,
    summary: '',
    difficulty: 2,
    expandable: true,
    x: null,
    y: null,
    hue: null,
    stage,
    lesson: null,
    rollup: { total: 1, started: 0, learned: 0, practiced: 0, mastered: 0 },
  }
}

/** Topics and deeper get a stage; roughly 60% new, the rest spread over the four later stages. */
function pickStage(r: () => number, bias: number): Stage {
  const x = r() * bias
  if (x > 0.95) return 'mastered'
  if (x > 0.88) return 'practiced'
  if (x > 0.76) return 'learned'
  if (x > 0.62) return 'started'
  return 'new'
}

/** Builder that numbers nodes from 1 in creation order and sets `ord` among siblings, as the store would. */
class Lib {
  nodes: GraphNode[] = []
  links: GraphLink[] = []
  private kids = new Map<number | null, number>()
  private next = 1
  constructor(base?: Graph) {
    if (base) {
      this.nodes = base.nodes.slice()
      this.links = base.links.slice()
      for (const n of base.nodes) {
        this.kids.set(n.parent_id, (this.kids.get(n.parent_id) ?? 0) + 1)
        this.next = Math.max(this.next, n.id + 1)
      }
    }
  }
  add(parent: GraphNode | null, title: string, stage: Stage = 'new'): GraphNode {
    const n = node(this.next++, parent, title, stage)
    const p = parent ? parent.id : null
    n.ord = this.kids.get(p) ?? 0
    this.kids.set(p, n.ord + 1)
    this.nodes.push(n)
    return n
  }
  graph(): Graph {
    return derive({ nodes: this.nodes, links: this.links })
  }
}

const RANK: Record<Stage, number> = { new: 0, started: 1, learned: 2, practiced: 3, mastered: 4 }

/** Recompute what the server derives from parent_id and stage: every node's depth and rollup. */
export function derive(g: Graph): Graph {
  const byId = new Map(g.nodes.map(n => [n.id, { ...n, rollup: { total: 0, started: 0, learned: 0, practiced: 0, mastered: 0 } }]))
  for (const n of byId.values()) {
    let depth = 0
    for (let c = n; c.parent_id !== null; c = byId.get(c.parent_id)!) depth++
    n.depth = depth
    const r = RANK[n.stage]
    for (let c: GraphNode | undefined = n; c; c = c.parent_id === null ? undefined : byId.get(c.parent_id)) {
      c.rollup.total++
      if (r >= 1) c.rollup.started++
      if (r >= 2) c.rollup.learned++
      if (r >= 3) c.rollup.practiced++
      if (r >= 4) c.rollup.mastered++
    }
  }
  return { nodes: g.nodes.map(n => byId.get(n.id)!), links: g.links }
}

function isAncestor(byId: Map<number, GraphNode>, a: GraphNode, b: GraphNode): boolean {
  for (let c: GraphNode | undefined = b; c; c = c.parent_id === null ? undefined : byId.get(c.parent_id)) if (c.id === a.id) return true
  return false
}

/**
 * Store-valid soft links between topics and deeper: never between a node and its ancestor, one per pair; within a
 * subject builds_on (src newer than dst, so acyclic), across subjects related (stored src < dst).
 */
function makeLinks(nodes: GraphNode[], r: () => number, count: number, firstId: number): GraphLink[] {
  const byId = new Map(nodes.map(n => [n.id, n]))
  const top = (n: GraphNode): number => {
    let c = n
    while (c.parent_id !== null) c = byId.get(c.parent_id)!
    return c.id
  }
  const subjects = nodes.filter(n => n.parent_id === null).map(n => n.id)
  const topics = nodes.filter(n => n.depth >= 2)
  const bySubject = new Map<number, GraphNode[]>()
  for (const t of topics) {
    const s = subjects.indexOf(top(t))
    bySubject.set(s, [...(bySubject.get(s) ?? []), t])
  }
  const nSub = bySubject.size
  const pairs = AFFINITY.filter(([a, b]) => a < nSub && b < nSub)
  const total = pairs.reduce((s, p) => s + p[2], 0)
  const seen = new Set<string>()
  const links: GraphLink[] = []
  const pick = <T>(xs: T[]) => xs[Math.floor(r() * xs.length)]
  let guard = 0
  while (links.length < count && guard++ < count * 50) {
    let a: GraphNode
    let b: GraphNode
    let within = false
    if (r() < 0.4) {
      const s = pick([...bySubject.values()])
      a = pick(s)
      b = pick(s)
      if (a.parent_id === b.parent_id) continue
      within = true
    } else {
      let x = r() * total
      let p = pairs[0]
      for (const q of pairs)
        if ((x -= q[2]) <= 0) {
          p = q
          break
        }
      // subjects beyond the catalog reuse its affinity with an offset
      const off = nSub > 8 && r() < 0.33 ? 8 : 0
      a = pick(bySubject.get(Math.min(nSub - 1, p[0] + off))!)
      b = pick(bySubject.get(p[1])!)
    }
    const key = a.id < b.id ? `${a.id}|${b.id}` : `${b.id}|${a.id}`
    if (a.id === b.id || seen.has(key) || isAncestor(byId, a, b) || isAncestor(byId, b, a)) continue
    seen.add(key)
    const [src, dst] = within ? (a.id > b.id ? [a, b] : [b, a]) : a.id < b.id ? [a, b] : [b, a]
    links.push({ id: firstId + links.length, src_id: src.id, dst_id: dst.id, kind: within ? 'builds_on' : 'related', why: '' })
  }
  return links
}

/** 8 subjects x 6 areas x 6 topics = 344 nodes, ~60 links (the galaxy track's 345-node library minus its core). */
export function makeLibrary(seed = 7): Graph {
  const r = rng(seed)
  const lib = new Lib()
  const bias = [1.15, 0.9, 1.1, 0.7, 1.0, 0.95, 1.2, 0.6]
  CATALOG.forEach(([sname, areas], si) => {
    const s = lib.add(null, sname)
    for (const [aname, topics] of areas) {
      const a = lib.add(s, aname)
      for (const t of topics) lib.add(a, t, pickStage(r, bias[si]))
    }
  })
  lib.links = makeLinks(lib.nodes, r, 60, 1)
  return lib.graph()
}

/** ~2,000 nodes: 12 subjects x 8 areas x 8 topics, ~24.5% of topics expanded into 6 concepts, ~300 links. */
export function makeStress(seed = 11): Graph {
  const r = rng(seed)
  const lib = new Lib()
  for (let si = 0; si < 12; si++) {
    const base = CATALOG[si % CATALOG.length]
    const s = lib.add(null, si < 8 ? base[0] : `${base[0]} II`)
    for (let ai = 0; ai < 8; ai++) {
      const area = base[1][ai % 6]
      const a = lib.add(s, ai < 6 ? area[0] : `${area[0]} (advanced)`)
      for (let ti = 0; ti < 8; ti++) {
        const t = lib.add(a, ti < 6 ? area[1][ti] : `${area[1][ti % 6]} II`, pickStage(r, 1))
        if (r() < 0.245) for (let ci = 0; ci < 6; ci++) lib.add(t, `${area[1][ti % 6]} · part ${ci + 1}`, pickStage(r, 0.9))
      }
    }
  }
  lib.links = makeLinks(lib.nodes, r, 300, 1)
  return lib.graph()
}

/** A new subject as Claude might propose it: 1 subject, 5 areas of 5 topics, plus links into the library. */
export function withSubject(g: Graph, title = 'Music Theory'): Graph {
  const lib = new Lib(g)
  const AREAS: [string, string[]][] = [
    ['Harmony', ['Intervals', 'Chords', 'Cadences', 'Voice Leading', 'Modes']],
    ['Rhythm', ['Meter', 'Syncopation', 'Polyrhythm', 'Tempo', 'Groove']],
    ['Acoustics', ['Frequency & Pitch', 'Overtones', 'Timbre', 'Room Acoustics', 'Tuning Systems']],
    ['Composition', ['Melody', 'Form', 'Counterpoint', 'Orchestration', 'Motif Development']],
    ['Music Production', ['DAWs', 'EQ', 'Compression', 'Mixing', 'Synthesis']],
  ]
  const s = lib.add(null, title)
  const made: GraphNode[][] = AREAS.map(([a, ts]) => {
    const an = lib.add(s, a)
    return ts.map(t => lib.add(an, t))
  })
  // Acoustics relates to physics waves; tuning to continued fractions; synthesis to circuits.
  const find = (t: string) => g.nodes.find(n => n.title === t)
  const pairs: [GraphNode, GraphNode | undefined][] = [
    [made[2][0], find('Interference') ?? find('Fourier Analysis')],
    [made[2][1], find('Fourier Analysis')],
    [made[2][4], find('Continued Fractions')],
    [made[4][4], find('Circuits')],
  ]
  let id = g.links.reduce((m, l) => Math.max(m, l.id), 0) + 1
  for (const [a, b] of pairs)
    if (b) lib.links.push({ id: id++, src_id: Math.min(a.id, b.id), dst_id: Math.max(a.id, b.id), kind: 'related', why: '' })
  return lib.graph()
}

/** `count` new leaves under one existing node (an expand, or a topic added to an area). */
export function withChildren(g: Graph, parentId: number, count: number, prefix: string): Graph {
  const lib = new Lib(g)
  const p = g.nodes.find(n => n.id === parentId)!
  const existing = g.nodes.filter(n => n.parent_id === parentId).length
  for (let i = 0; i < count; i++) lib.add(p, `${prefix} ${existing + i + 1}`)
  return lib.graph()
}

/** A new area with `topics` topics under a subject. */
export function withArea(g: Graph, subjectId: number, topics: number): Graph {
  const lib = new Lib(g)
  const a = lib.add(g.nodes.find(n => n.id === subjectId)!, 'New Area')
  for (let i = 0; i < topics; i++) lib.add(a, `New Topic ${i + 1}`)
  return lib.graph()
}

// ---------------------------------------------------------------- metrics

/** How far each node of `before` moved in `after`. */
export function displacement(before: Positions, after: Positions): { max: number; moved: number } {
  let max = 0
  let moved = 0
  for (const [id, a] of before) {
    const b = after.get(id)
    if (!b) continue
    const d = Math.hypot(a.x - b.x, a.y - b.y)
    max = Math.max(max, d)
    if (d > 1e-9) moved++
  }
  return { max, moved }
}

/** Pairs of nodes closer than their collision radii (same subject) or radii + GALAXY_GAP / 2 (different subjects). */
export function overlaps(lib: Library, pos: Positions): { same: number; cross: number } {
  const pts = lib.nodes.filter(n => pos.has(n.id)).map(n => ({ ...pos.get(n.id)!, n }))
  const qt = quadtree<(typeof pts)[number]>().x(d => d.x).y(d => d.y).addAll(pts)
  let same = 0
  let cross = 0
  for (const p of pts) {
    const R = rad(p.n.depth) + RAD[0] + GALAXY_GAP
    qt.visit((q, x0, y0, x1, y1) => {
      if (!('length' in q)) {
        let leaf: typeof q | undefined = q
        while (leaf) {
          const e = leaf.data
          if (e.n.id > p.n.id) {
            const d = Math.hypot(e.x - p.x, e.y - p.y)
            if (e.n.subject === p.n.subject) {
              if (d < rad(e.n.depth) + rad(p.n.depth)) same++
            } else if (d < rad(e.n.depth) + rad(p.n.depth) + GALAXY_GAP / 2 && p.n.depth > 0 && e.n.depth > 0) cross++
          }
          leaf = leaf.next
        }
      }
      return x0 > p.x + R || x1 < p.x - R || y0 > p.y + R || y1 < p.y - R
    })
  }
  return { same, cross }
}
