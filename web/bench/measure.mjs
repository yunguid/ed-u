// node bench/measure.mjs <app url> [cpu throttle, default 1]
// FPS and main-thread cost over the galaxy track's scripted camera path (fit -> near over 2.1 s, a pan circle at
// k 1.2 for 1.8 s, back to fit over 2.1 s), 1440x900 at DPR 2 in headless Chrome. Main thread per frame is CDP
// TaskDuration over the path divided by frames; draw ms is the renderer's own time per frame.
import { cameras, openBrowser, openGalaxy } from './galaxy-page.mjs'

const [url, throttle = '1'] = process.argv.slice(2)
const browser = await openBrowser()
const { context, page, errors } = await openGalaxy(browser, url)
const cdp = await context.newCDPSession(page)
await cdp.send('Performance.enable')
if (+throttle > 1) await cdp.send('Emulation.setCPUThrottlingRate', { rate: +throttle })
const metric = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map(m => [m.name, m.value]))
const views = await cameras(page)

const m0 = await metric()
const run = await page.evaluate(async ({ far, near }) => {
  const g = window.__galaxy
  const f0 = g.frameMs().length
  const ts = []
  const T = 6000
  await new Promise(done => {
    const t0 = performance.now()
    const step = now => {
      const t = (now - t0) / T
      ts.push(now)
      let v
      if (t < 0.35) {
        const e = t / 0.35
        v = { cx: far.cx + (near.cx - far.cx) * e, cy: far.cy + (near.cy - far.cy) * e, k: Math.exp(Math.log(far.k) + (Math.log(near.k) - Math.log(far.k)) * e) }
      } else if (t < 0.65) {
        const a = ((t - 0.35) / 0.3) * Math.PI * 2
        v = { cx: near.cx + Math.cos(a) * 500 - 500, cy: near.cy + Math.sin(a) * 350, k: 1.2 }
      } else {
        const e = (t - 0.65) / 0.35
        v = { cx: near.cx + (far.cx - near.cx) * e, cy: near.cy + (far.cy - near.cy) * e, k: Math.exp(Math.log(1.2) + (Math.log(far.k) - Math.log(1.2)) * e) }
      }
      g.setView(v)
      if (t < 1) requestAnimationFrame(step)
      else done()
    }
    requestAnimationFrame(step)
  })
  const draw = g.frameMs().slice(f0).sort((a, b) => a - b)
  return { ts, drawP50: draw[Math.floor(draw.length / 2)], drawP95: draw[Math.floor(draw.length * 0.95)], nodes: g.positions().length - 1 }
}, views)
const m1 = await metric()

const gaps = run.ts.slice(1).map((t, i) => t - run.ts[i]).sort((a, b) => a - b)
const frames = run.ts.length
const seconds = (run.ts[frames - 1] - run.ts[0]) / 1000
console.log(
  JSON.stringify({
    url,
    nodes: run.nodes,
    throttle: +throttle,
    frames,
    fps: +((frames - 1) / seconds).toFixed(1),
    frameP50: +gaps[Math.floor(gaps.length / 2)].toFixed(1),
    frameMax: +gaps[gaps.length - 1].toFixed(1),
    over20ms: gaps.filter(d => d > 20).length,
    mainThreadMsPerFrame: +(((m1.TaskDuration - m0.TaskDuration) * 1000) / frames).toFixed(2),
    scriptMsPerFrame: +(((m1.ScriptDuration - m0.ScriptDuration) * 1000) / frames).toFixed(2),
    drawP50: +run.drawP50.toFixed(2),
    drawP95: +run.drawP95.toFixed(2),
    errors,
  }),
)
await browser.close()
