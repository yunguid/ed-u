// RESTART='<shell command that restarts the edu server>' node bench/ux.mjs <app url> <edu server url> <out prefix>
// Interaction screenshots in the real app: hover path, click-select (node panel open), a new subject and an expand
// created through the API and picked up by the app's own refetch (restarting the server drops the event stream; the
// app refetches the graph when it reopens), each shot mid-spawn and done, and Cmd-K search. Prints what moved and
// what the server stored.
import { execSync } from 'node:child_process'
import { cameras, openBrowser, openGalaxy } from './galaxy-page.mjs'

const [url, server, prefix] = process.argv.slice(2)
const post = async (path, body) => {
  const res = await fetch(server + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (!res.ok) throw new Error(`${path}: ${res.status} ${await res.text()}`)
  return res.json()
}
const graph = async () => (await fetch(server + '/api/graph')).json()

const browser = await openBrowser()
const { page, errors } = await openGalaxy(browser, url)
const views = await cameras(page)
const shot = async name => page.screenshot({ path: `${prefix}-${name}.png` })
const byTitle = async title => (await graph()).nodes.find(n => n.title === title)

// hover path: RSA Mathematics has links into other subjects
await page.evaluate(v => window.__galaxy.setView({ ...v, k: 1.25 }), views.mid)
await page.waitForTimeout(400)
const rsa = await byTitle('RSA Mathematics')
const at = await page.evaluate(id => window.__galaxy.screenOf(id), rsa.id)
await page.mouse.move(at.x, at.y)
await page.waitForTimeout(400)
await shot('hover')
await page.mouse.click(at.x, at.y)
await page.waitForTimeout(700)
await shot('selected')
console.log('selected, node panel open:', await page.evaluate(() => !!document.querySelector('aside.drawer')))
await page.keyboard.press('Escape')
await page.mouse.move(5, 895)

/** Make the app refetch the graph: its event stream drops with the server and the app refetches when it reopens. */
async function refetchAndWatch(label, midMs) {
  const before = new Map(await page.evaluate(() => window.__galaxy.positions()))
  execSync(process.env.RESTART, { stdio: 'inherit' })
  await page.waitForFunction(n => window.__galaxy.positions().length > n, before.size, { timeout: 30000, polling: 'raf' })
  await page.waitForTimeout(midMs)
  await shot(`${label}-mid`)
  await page.waitForTimeout(3000)
  await shot(`${label}-done`)
  const after = new Map(await page.evaluate(() => window.__galaxy.positions()))
  let moved = 0
  for (const [id, p] of before) if (after.get(id).x !== p.x || after.get(id).y !== p.y) moved++
  const g = await graph()
  const unstored = g.nodes.filter(n => n.x === null).length
  const differ = g.nodes.filter(n => after.get(n.id).x !== n.x || after.get(n.id).y !== n.y).length
  console.log(label, JSON.stringify({ added: after.size - before.size, existingMoved: moved, unstoredOnServer: unstored, drawnVsStoredDiffer: differ }))
}

// a new subject: 1 + 5 areas x 5 topics, with 4 related links into the library
await page.evaluate(v => window.__galaxy.setView(v), views.far)
const AREAS = [
  ['Harmony', ['Intervals', 'Chords', 'Cadences', 'Voice Leading', 'Modes']],
  ['Rhythm', ['Meter', 'Syncopation', 'Polyrhythm', 'Tempo', 'Groove']],
  ['Acoustics', ['Frequency & Pitch', 'Overtones', 'Timbre', 'Room Acoustics', 'Tuning Systems']],
  ['Composition', ['Melody', 'Form', 'Counterpoint', 'Orchestration', 'Motif Development']],
  ['Music Production', ['DAWs', 'EQ', 'Compression', 'Mixing', 'Synthesis']],
]
const music = await post('/api/nodes', { title: 'Music Theory', parent_id: null })
const made = {}
for (const [a, ts] of AREAS) {
  const area = await post('/api/nodes', { title: a, parent_id: music.id })
  for (const t of ts) made[t] = (await post('/api/nodes', { title: t, parent_id: area.id })).id
}
for (const [mine, theirs] of [['Frequency & Pitch', 'Interference'], ['Overtones', 'Fourier Analysis'], ['Tuning Systems', 'Continued Fractions'], ['Synthesis', 'Circuits']])
  await post('/api/links', { src_id: made[mine], dst_id: (await byTitle(theirs)).id, kind: 'related' })
await refetchAndWatch('spawn', 900)

// an expand: 8 concepts under a topic
const topic = await byTitle('Supply & Demand')
for (let i = 1; i <= 8; i++) await post('/api/nodes', { title: `Supply & Demand concept ${i}`, parent_id: topic.id })
await refetchAndWatch('expand', 800)

// Cmd-K search: typing flies to the best match and lights its path; Enter selects it
await page.keyboard.press('Meta+K')
await page.keyboard.type('fourier', { delay: 30 })
await page.waitForTimeout(900)
await shot('search')
await page.keyboard.press('Enter')
await page.waitForTimeout(800)
console.log('search selected:', await page.evaluate(() => document.querySelector('aside.drawer')?.getAttribute('aria-label')))
await shot('search-selected')
console.log('console errors:', JSON.stringify(errors))
await browser.close()
