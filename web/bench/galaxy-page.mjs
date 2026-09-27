// Shared Playwright helpers for the galaxy benchmarks and screenshots: the installed Chrome (headless, real GPU,
// muted), a 1440x900 DPR 2 page on the app, and the far/mid/near cameras of the galaxy track's prototype.
import { chromium } from 'playwright-core'

const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'

export async function openBrowser() {
  return chromium.launch({ executablePath: CHROME, headless: true, args: ['--mute-audio'] })
}

/** A page on `url` once the galaxy has a model, its fonts are in and the first-load spawn is over. */
export async function openGalaxy(browser, url, { settleMs = 2600 } = {}) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
  const page = await context.newPage()
  const errors = []
  page.on('console', m => {
    if (m.type() === 'error') errors.push(m.text())
  })
  page.on('pageerror', e => errors.push('PAGEERROR ' + e.message))
  await page.goto(url)
  await page.waitForFunction(() => window.__galaxy?.ready(), null, { timeout: 60000 })
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(settleMs)
  return { context, page, errors }
}

/**
 * Cameras as in the prototype: far fits the library; mid frames the first subject's galaxy; near sits on the first
 * area of the first subject and its topics at k 3.2 (topic cards).
 */
export async function cameras(page) {
  return page.evaluate(async () => {
    const graph = await (await fetch('/api/graph')).json()
    const pos = new Map(window.__galaxy.positions())
    const box = document.querySelector('.galaxy__host').getBoundingClientRect()
    const fit = pts => {
      const xs = pts.map(p => p.x)
      const ys = pts.map(p => p.y)
      const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
      return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, k: Math.min((box.width - 140) / (x1 - x0), (box.height - 140) / (y1 - y0)) }
    }
    const kids = id => graph.nodes.filter(n => n.parent_id === id)
    const subject = graph.nodes.find(n => n.parent_id === null)
    const s = pos.get(subject.id)
    const under = []
    const walk = id => kids(id).forEach(k => (under.push(k.id), walk(k.id)))
    walk(subject.id)
    const r = Math.max(...under.map(id => Math.hypot(pos.get(id).x - s.x, pos.get(id).y - s.y))) + 30
    const area = kids(subject.id)[0]
    const near = [area.id, ...kids(area.id).map(k => k.id)].map(id => pos.get(id))
    return {
      far: fit([...pos.values()]),
      mid: { cx: s.x, cy: s.y, k: Math.min(1.6, (box.height - 120) / (r * 2)) },
      near: { cx: near.reduce((a, p) => a + p.x, 0) / near.length, cy: near.reduce((a, p) => a + p.y, 0) / near.length, k: 3.2 },
    }
  })
}
