// node bench/persist.mjs <app url>  (against a server whose library has never been placed)
// 1. First load: every node is placed and stored, and what the tab draws is exactly what the server stored.
// 2. Reload: nothing moves and nothing is sent to POST /api/layout.
// 3. Two tabs, insert-only: new nodes are created; tab A places and stores them; tab B read the graph before A's
//    positions landed and, with an extra star where A put the new area, computes other positions. The server keeps A's
//    (insert-only) and B adopts them.
import { openBrowser, openGalaxy } from './galaxy-page.mjs'

const [url] = process.argv.slice(2)
const api = async (path, body) => {
  const res = await fetch(new URL(path, url), body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (!res.ok) throw new Error(`${path}: ${res.status} ${await res.text()}`)
  return res.json()
}
const drawn = page => page.evaluate(() => window.__galaxy.positions())
/** Nodes whose drawn position is not exactly the stored one. */
function mismatches(positions, graph) {
  const at = new Map(positions)
  return graph.nodes.filter(n => n.x === null || at.get(n.id)?.x !== n.x || at.get(n.id)?.y !== n.y).map(n => n.id)
}
const layoutPosts = page => {
  const bodies = []
  page.on('request', r => {
    if (r.url().endsWith('/api/layout')) bodies.push(JSON.parse(r.postData()))
  })
  return bodies
}

const browser = await openBrowser()
const before = await api('/api/graph')
console.log('unplaced before first load:', before.nodes.filter(n => n.x === null).length, 'of', before.nodes.length)

const a = await openGalaxy(browser, url)
const first = await api('/api/graph')
console.log('first load', JSON.stringify({ stored: first.nodes.filter(n => n.x !== null).length, subjectsWithHue: first.nodes.filter(n => n.parent_id === null && n.hue !== null).length, drawnVsStored: mismatches(await drawn(a.page), first).length }))

const posts = layoutPosts(a.page)
const drawnBefore = new Map(await drawn(a.page))
await a.page.reload()
await a.page.waitForFunction(() => window.__galaxy?.ready())
await a.page.waitForTimeout(1500)
const afterReload = await drawn(a.page)
let moved = 0
for (const [id, p] of afterReload) if (drawnBefore.get(id).x !== p.x || drawnBefore.get(id).y !== p.y) moved++
console.log('reload', JSON.stringify({ nodes: afterReload.length - 1, moved, layoutPosts: posts.length, drawnVsStored: mismatches(afterReload, await api('/api/graph')).length }))

// new nodes: an area with 6 topics under the first subject
const subject = first.nodes.find(n => n.parent_id === null)
const area = await api('/api/nodes', { title: 'Two-tab area', parent_id: subject.id })
for (let i = 1; i <= 6; i++) await api('/api/nodes', { title: `Two-tab topic ${i}`, parent_id: area.id })
const created = [area.id, ...(await api('/api/graph')).nodes.filter(n => n.parent_id === area.id).map(n => n.id)]

// tab B reads the graph now, before tab A has placed anything
const unplaced = await api('/api/graph')
// tab A places and stores them
await a.page.reload()
await a.page.waitForFunction(() => window.__galaxy?.ready())
await a.page.waitForTimeout(2500)
const stored = await api('/api/graph')
const aSpot = stored.nodes.find(n => n.id === area.id)

const bContext = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
const b = await bContext.newPage()
const bPosts = layoutPosts(b)
await b.route('**/api/graph', async route => {
  // B's stale read, plus a star where A put the new area so B's insert picks another spot
  const blocker = { ...subject, id: 999999, parent_id: subject.id, depth: 1, title: 'Blocker', x: aSpot.x, y: aSpot.y, hue: null }
  await route.fulfill({ json: { nodes: [...unplaced.nodes, blocker], links: unplaced.links } })
})
await b.goto(url)
await b.waitForFunction(() => window.__galaxy?.ready())
await b.waitForTimeout(2500)
const sent = new Map(bPosts.flatMap(body => body.positions).map(p => [p.id, p]))
const bDrawn = new Map(await drawn(b))
const final = new Map((await api('/api/graph')).nodes.map(n => [n.id, n]))
console.log(
  'two tabs',
  JSON.stringify({
    created: created.length,
    bSent: created.filter(id => sent.has(id)).length,
    bSentDiffersFromStored: created.filter(id => sent.get(id)?.x !== final.get(id).x || sent.get(id)?.y !== final.get(id).y).length,
    storedEqualsA: created.every(id => stored.nodes.find(n => n.id === id).x === final.get(id).x),
    bDrawsStored: created.filter(id => bDrawn.get(id).x === final.get(id).x && bDrawn.get(id).y === final.get(id).y).length,
  }),
)
console.log('console errors:', JSON.stringify([...a.errors]))
await browser.close()
