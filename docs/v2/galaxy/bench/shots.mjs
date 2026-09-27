// node bench/shots.mjs <renderer> <set> [levels]  -> shots/<r>-<set>-<level>.png
import { chromium } from 'playwright-core'
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const [r = 'canvas', set = 'lib', lv = 'far,mid,near'] = process.argv.slice(2)
const b = await chromium.launch({ executablePath: CHROME, headless: true, args: ['--mute-audio'] })
const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
const p = await ctx.newPage()
const errs = []
p.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errs.push(m.text()) })
p.on('pageerror', e => errs.push('PAGEERROR ' + e.message))
await p.goto(`http://127.0.0.1:5199/?r=${r}&set=${set}`)
await p.waitForFunction(() => window.__galaxy?.ready, null, { timeout: 60000 })
await p.evaluate(() => document.fonts.ready)
for (const level of lv.split(',')) {
  await p.evaluate(l => window.__galaxy.setView(window.__galaxy.viewFor(l)), level)
  await p.waitForTimeout(r === 'flow' ? 900 : 300)
  const path = `shots/${r}-${set}-${level}.png`
  await p.screenshot({ path })
  console.log(path, JSON.stringify(await p.evaluate(() => ({ view: window.__galaxy.getView(), labels: window.__labels }))))
}
console.log('errors:', errs.slice(0, 5))
await b.close()
