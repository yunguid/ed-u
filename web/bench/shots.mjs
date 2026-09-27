// node bench/shots.mjs <app url> <out prefix>  -> <prefix>-{far,mid,near}.png, with the label count at each camera
import { cameras, openBrowser, openGalaxy } from './galaxy-page.mjs'

const [url, prefix] = process.argv.slice(2)
const browser = await openBrowser()
const { page, errors } = await openGalaxy(browser, url)
const views = await cameras(page)
for (const level of ['far', 'mid', 'near']) {
  await page.evaluate(v => window.__galaxy.setView(v), views[level])
  await page.waitForTimeout(500)
  await page.screenshot({ path: `${prefix}-${level}.png` })
  console.log(level, JSON.stringify({ view: views[level], labels: await page.evaluate(() => window.__galaxy.labels().length) }))
}
console.log('console errors:', JSON.stringify(errors))
await browser.close()
