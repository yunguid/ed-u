// node bench/measure.mjs [renderers] [sets] [throttles]
// Chrome 153 headless (real Metal GPU), 1440x900 @2x. Per run: load/layout time, FPS over an identical programmatic
// camera path (fit -> near -> pan -> fit), main-thread ms/frame from CDP Performance metrics, a real-input pass
// (mouse drag + wheel), and one insert (new subject) with displacement + FPS during the spawn animation.
import { chromium } from 'playwright-core'
import { writeFileSync, existsSync, readFileSync } from 'node:fs'
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const [rs = 'canvas,sigma,flow', sets = 'lib,stress', thr = '1,4', extra = ''] = process.argv.slice(2)
const OUT = new URL('../results/measure.json', import.meta.url)
const results = existsSync(OUT) ? JSON.parse(readFileSync(OUT, 'utf8')) : {}

const stats = ts => {
  const d = ts.slice(1).map((t, i) => t - ts[i]).sort((a, b) => a - b)
  const dur = ts[ts.length - 1] - ts[0]
  return { frames: ts.length, fps: +((ts.length - 1) / (dur / 1000)).toFixed(1), p50: +d[Math.floor(d.length / 2)].toFixed(1), p95: +d[Math.floor(d.length * 0.95)].toFixed(1), max: +d[d.length - 1].toFixed(1), over20ms: d.filter(x => x > 20).length }
}
const metric = async (cdp) => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map(m => [m.name, m.value]))

const browser = await chromium.launch({ executablePath: CHROME, headless: true, args: ['--mute-audio'] })
for (const r of rs.split(','))
  for (const set of sets.split(','))
    for (const t of thr.split(',').map(Number)) {
      const key = `${r}${extra ? '+' + extra : ''}.${set}.x${t}`
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
      const p = await ctx.newPage()
      const cdp = await ctx.newCDPSession(p)
      await cdp.send('Performance.enable')
      if (t > 1) await cdp.send('Emulation.setCPUThrottlingRate', { rate: t })
      const errs = []
      p.on('pageerror', e => errs.push(e.message))
      await p.goto(`http://127.0.0.1:5199/?r=${r}&set=${set}${extra ? '&' + extra : ''}`)
      await p.waitForFunction(() => window.__galaxy?.ready, null, { timeout: 120000 })
      const load = await p.evaluate(() => ({ layoutMs: +window.__galaxy.layoutMs.toFixed(1), readyAtMs: +performance.now().toFixed(0), n: window.__galaxy.n, links: window.__galaxy.links }))
      await p.evaluate(() => document.fonts.ready)
      await p.waitForTimeout(400)

      // 1) identical programmatic camera path, 6 s
      const m0 = await metric(cdp)
      const path = await p.evaluate(async () => {
        const g = window.__galaxy
        const fit = g.viewFor('far')
        const near = g.viewFor('near')
        const f0 = g.frameMs().length
        const ts = []
        const T = 6000
        await new Promise(res => {
          const t0 = performance.now()
          const step = now => {
            const t = (now - t0) / T
            ts.push(now)
            let v
            if (t < 0.35) { const e = t / 0.35; v = { cx: fit.cx + (near.cx - fit.cx) * e, cy: fit.cy + (near.cy - fit.cy) * e, k: Math.exp(Math.log(fit.k) + (Math.log(near.k) - Math.log(fit.k)) * e) } }
            else if (t < 0.65) { const a = ((t - 0.35) / 0.3) * Math.PI * 2; v = { cx: near.cx + Math.cos(a) * 500 - 500, cy: near.cy + Math.sin(a) * 350, k: 1.2 } }
            else { const e = (t - 0.65) / 0.35; v = { cx: near.cx + (fit.cx - near.cx) * e, cy: near.cy + (fit.cy - near.cy) * e, k: Math.exp(Math.log(1.2) + (Math.log(fit.k) - Math.log(1.2)) * e) } }
            g.setView(v)
            if (t < 1) requestAnimationFrame(step)
            else res()
          }
          requestAnimationFrame(step)
        })
        const fm = g.frameMs().slice(f0).sort((a, b) => a - b)
        return { ts, drawP50: fm.length ? +fm[Math.floor(fm.length / 2)].toFixed(2) : null, drawP95: fm.length ? +fm[Math.floor(fm.length * 0.95)].toFixed(2) : null }
      })
      const m1 = await metric(cdp)
      const sp = stats(path.ts)
      const perFrame = k => +(((m1[k] - m0[k]) * 1000) / sp.frames).toFixed(2)
      const pathRes = { ...sp, drawP50: path.drawP50, drawP95: path.drawP95, taskMsPerFrame: perFrame('TaskDuration'), scriptMsPerFrame: perFrame('ScriptDuration'), layoutMsPerFrame: perFrame('LayoutDuration'), styleMsPerFrame: perFrame('RecalcStyleDuration') }

      // 2) real input: drag-pan 90 steps + 24 wheel events in, 24 out
      await p.evaluate(() => window.__galaxy.setView(window.__galaxy.viewFor('mid')))
      await p.waitForTimeout(300)
      await p.evaluate(() => { window.__ts = []; const f = t => { window.__ts.push(t); if (!window.__stop) requestAnimationFrame(f) }; window.__stop = false; requestAnimationFrame(f) })
      await p.mouse.move(700, 480)
      await p.mouse.down()
      for (let i = 0; i < 90; i++) await p.mouse.move(700 + Math.sin(i / 14) * 300, 480 + Math.cos(i / 14) * 180)
      await p.mouse.up()
      for (let i = 0; i < 24; i++) { await p.mouse.wheel(0, -50); await p.waitForTimeout(16) }
      for (let i = 0; i < 24; i++) { await p.mouse.wheel(0, 50); await p.waitForTimeout(16) }
      const real = stats(await p.evaluate(() => { window.__stop = true; return window.__ts }))

      // 3) insert a new subject (31 nodes): displacement + FPS during spawn
      await p.evaluate(() => window.__galaxy.setView(window.__galaxy.viewFor('far')))
      await p.waitForTimeout(300)
      const ins = await p.evaluate(async () => {
        const ts = []
        let stop = false
        const f = t => { ts.push(t); if (!stop) requestAnimationFrame(f) }
        requestAnimationFrame(f)
        const r = window.__galaxy.insert('subject')
        await new Promise(res => setTimeout(res, 2200))
        stop = true
        return { r, ts }
      })
      const spawn = stats(ins.ts)
      results[key] = { load, path: pathRes, realInput: real, insert: { ...ins.r, displacement: Object.fromEntries(Object.entries(ins.r.displacement).map(([k, v]) => [k, +(+v).toFixed(3)])), ms: +ins.r.ms.toFixed(1), spawnFps: spawn.fps, spawnP95: spawn.p95, spawnMax: spawn.max }, errors: errs }
      console.log(key, JSON.stringify(results[key]))
      await ctx.close()
      writeFileSync(OUT, JSON.stringify(results, null, 1))
    }
await browser.close()
