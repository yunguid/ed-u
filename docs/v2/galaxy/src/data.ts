// Synthetic library: Library -> subjects -> areas -> topics (-> concepts), plus cross-links.
// Deterministic (seeded) so every renderer and every benchmark sees the same graph.

export type NodeState = 'not_ready' | 'ready' | 'in_progress' | 'learned'
export type GNode = {
  id: string
  title: string
  parent: string | null
  depth: number // 0 root, 1 subject, 2 area, 3 topic, 4 concept
  subject: number // index into subject hue list; -1 for root
  state: NodeState
}
export type GLink = { a: string; b: string }
export type Library = { nodes: GNode[]; links: GLink[] }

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

export const SUBJECT_NAMES = CATALOG.map(c => c[0])

// Cross-subject affinity: pairs that plausibly link, weighted.
const AFFINITY: [number, number, number][] = [
  [0, 1, 5], [0, 2, 5], [0, 4, 3], [1, 2, 2], [1, 6, 2], [2, 4, 1], [3, 5, 3], [3, 1, 1], [7, 4, 2], [7, 0, 1], [7, 1, 1], [7, 2, 1], [6, 2, 2], [5, 1, 1],
]

function pickState(r: () => number, bias: number): NodeState {
  const x = r() * bias
  if (x > 0.84) return 'learned'
  if (x > 0.78) return 'in_progress'
  if (x > 0.6) return 'ready'
  return 'not_ready'
}

/** ~345 nodes, ~60 cross-links. */
export function makeLibrary(seed = 7): Library {
  const r = rng(seed)
  const nodes: GNode[] = [{ id: 'root', title: 'Library', parent: null, depth: 0, subject: -1, state: 'not_ready' }]
  const bias = [1.15, 0.9, 1.1, 0.7, 1.0, 0.95, 1.2, 0.6]
  CATALOG.forEach(([sname, areas], si) => {
    const sid = `s${si}`
    nodes.push({ id: sid, title: sname, parent: 'root', depth: 1, subject: si, state: 'not_ready' })
    areas.forEach(([aname, topics], ai) => {
      const aid = `${sid}a${ai}`
      nodes.push({ id: aid, title: aname, parent: sid, depth: 2, subject: si, state: 'not_ready' })
      topics.forEach((t, ti) => nodes.push({ id: `${aid}t${ti}`, title: t, parent: aid, depth: 3, subject: si, state: pickState(r, bias[si]) }))
    })
  })
  return { nodes, links: makeLinks(nodes, r, 60) }
}

/**
 * ~2,000 nodes: 12 subjects x 8 areas x 8 topics, ~185 topics expanded into 6 concepts, ~300 cross-links.
 * `huge` (ceiling test only): 24 subjects x 10 areas x 10 topics, half expanded into 7 concepts -> ~10,900 nodes, 1,500 links.
 */
export function makeStress(seed = 11, huge = false): Library {
  const r = rng(seed)
  const nodes: GNode[] = [{ id: 'root', title: 'Library', parent: null, depth: 0, subject: -1, state: 'not_ready' }]
  const S = huge ? 24 : 12
  const A = huge ? 10 : 8
  const P = huge ? 0.5 : 0.245
  const Cn = huge ? 7 : 6
  for (let si = 0; si < S; si++) {
    const base = CATALOG[si % CATALOG.length]
    const sid = `s${si}`
    nodes.push({ id: sid, title: si < 8 ? base[0] : `${base[0]} II`, parent: 'root', depth: 1, subject: si, state: 'not_ready' })
    for (let ai = 0; ai < A; ai++) {
      const area = base[1][ai % 6]
      const aid = `${sid}a${ai}`
      nodes.push({ id: aid, title: ai < 6 ? area[0] : `${area[0]} (advanced)`, parent: sid, depth: 2, subject: si, state: 'not_ready' })
      for (let ti = 0; ti < A; ti++) {
        const tid = `${aid}t${ti}`
        nodes.push({ id: tid, title: ti < 6 ? area[1][ti] : `${area[1][ti % 6]} II`, parent: aid, depth: 3, subject: si, state: pickState(r, 1) })
        if (r() < P) for (let ci = 0; ci < Cn; ci++) nodes.push({ id: `${tid}c${ci}`, title: `${area[1][ti % 6]} · part ${ci + 1}`, parent: tid, depth: 4, subject: si, state: pickState(r, 0.9) })
      }
    }
  }
  return { nodes, links: makeLinks(nodes, r, huge ? 1500 : 300) }
}

function makeLinks(nodes: GNode[], r: () => number, count: number): GLink[] {
  const topics = nodes.filter(n => n.depth >= 3)
  const bySubject = new Map<number, GNode[]>()
  for (const t of topics) bySubject.set(t.subject, [...(bySubject.get(t.subject) ?? []), t])
  const nSub = bySubject.size
  const pairs = AFFINITY.filter(([a, b]) => a < nSub && b < nSub)
  const total = pairs.reduce((s, p) => s + p[2], 0)
  const seen = new Set<string>()
  const links: GLink[] = []
  const pick = <T,>(xs: T[]) => xs[Math.floor(r() * xs.length)]
  let guard = 0
  while (links.length < count && guard++ < count * 50) {
    let a: GNode, b: GNode
    if (r() < 0.4) {
      // within a subject, across areas
      const s = pick([...bySubject.values()])
      a = pick(s)
      b = pick(s)
      if (a.parent === b.parent) continue
    } else {
      let x = r() * total
      let p = pairs[0]
      for (const q of pairs) if ((x -= q[2]) <= 0) { p = q; break }
      // subjects beyond the catalog reuse its affinity with an offset
      const off = nSub > 8 && r() < 0.33 ? 8 : 0
      const sa = Math.min(nSub - 1, p[0] + off), sb = p[1]
      a = pick(bySubject.get(sa)!)
      b = pick(bySubject.get(sb)!)
    }
    const key = a.id < b.id ? `${a.id}|${b.id}` : `${b.id}|${a.id}`
    if (a.id === b.id || seen.has(key)) continue
    seen.add(key)
    links.push({ a: a.id, b: b.id })
  }
  return links
}

/** A new subject as Claude might propose it: 1 subject, 5 areas, 5 topics each, plus links into the library. */
export function newSubject(lib: Library, seed = 99): Library {
  const r = rng(seed)
  const si = Math.max(...lib.nodes.map(n => n.subject)) + 1
  const sid = `s${si}`
  const AREAS: [string, string[]][] = [
    ['Harmony', ['Intervals', 'Chords', 'Cadences', 'Voice Leading', 'Modes']],
    ['Rhythm', ['Meter', 'Syncopation', 'Polyrhythm', 'Tempo', 'Groove']],
    ['Acoustics', ['Frequency & Pitch', 'Overtones', 'Timbre', 'Room Acoustics', 'Tuning Systems']],
    ['Composition', ['Melody', 'Form', 'Counterpoint', 'Orchestration', 'Motif Development']],
    ['Music Production', ['DAWs', 'EQ', 'Compression', 'Mixing', 'Synthesis']],
  ]
  const nodes: GNode[] = [{ id: sid, title: 'Music Theory', parent: 'root', depth: 1, subject: si, state: 'not_ready' }]
  AREAS.forEach(([a, ts], ai) => {
    const aid = `${sid}a${ai}`
    nodes.push({ id: aid, title: a, parent: sid, depth: 2, subject: si, state: 'not_ready' })
    ts.forEach((t, ti) => nodes.push({ id: `${aid}t${ti}`, title: t, parent: aid, depth: 3, subject: si, state: 'not_ready' }))
  })
  // Acoustics builds on physics waves; harmony on math ratios.
  const find = (title: string) => lib.nodes.find(n => n.title === title)?.id
  const links: GLink[] = []
  const pairs: [string, string | undefined][] = [
    [`${sid}a2t0`, find('Interference') ?? find('Fourier Analysis')],
    [`${sid}a2t1`, find('Fourier Analysis')],
    [`${sid}a2t4`, find('Continued Fractions')],
    [`${sid}a4t4`, find('Circuits')],
  ]
  for (const [a, b] of pairs) if (b) links.push({ a, b })
  void r
  return { nodes, links }
}

/** New leaves under one existing parent (e.g. "go deeper" on a topic, or a new area under a subject). */
export function newChildren(lib: Library, parentId: string, count: number, prefix = 'Subtopic'): Library {
  const p = lib.nodes.find(n => n.id === parentId)!
  const existing = lib.nodes.filter(n => n.parent === parentId).length
  const nodes: GNode[] = []
  for (let i = 0; i < count; i++) nodes.push({ id: `${parentId}n${existing + i}`, title: `${prefix} ${existing + i + 1}`, parent: parentId, depth: p.depth + 1, subject: p.subject, state: 'not_ready' })
  return { nodes, links: [] }
}

/** A new area with topics under an existing subject. */
export function newArea(lib: Library, subjectId: string, topics = 6): Library {
  const s = lib.nodes.find(n => n.id === subjectId)!
  const k = lib.nodes.filter(n => n.parent === subjectId).length
  const aid = `${subjectId}a${k}`
  const nodes: GNode[] = [{ id: aid, title: 'New Area', parent: subjectId, depth: 2, subject: s.subject, state: 'not_ready' }]
  for (let i = 0; i < topics; i++) nodes.push({ id: `${aid}t${i}`, title: `New Topic ${i + 1}`, parent: aid, depth: 3, subject: s.subject, state: 'not_ready' })
  return { nodes, links: [] }
}
