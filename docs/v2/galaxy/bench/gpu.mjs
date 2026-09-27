import { chromium } from 'playwright-core'
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
for (const extra of [[], ['--use-angle=metal', '--enable-gpu-rasterization', '--ignore-gpu-blocklist']]) {
  const b = await chromium.launch({ executablePath: CHROME, headless: true, args: ['--mute-audio', ...extra] })
  const p = await b.newPage()
  await p.setContent('<canvas id=c></canvas>')
  const r = await p.evaluate(async () => {
    const gl = document.getElementById('c').getContext('webgl')
    const ext = gl.getExtension('WEBGL_debug_renderer_info')
    const ren = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'n/a'
    const ts = []
    await new Promise(res => { let n = 0; const f = t => { ts.push(t); if (++n < 121) requestAnimationFrame(f); else res() }; requestAnimationFrame(f) })
    const d = ts.slice(1).map((t, i) => t - ts[i]).sort((a, b) => a - b)
    return { ren, ua: navigator.userAgent, medianFrameMs: d[60], dpr: devicePixelRatio }
  })
  console.log(JSON.stringify(extra), JSON.stringify(r))
  await b.close()
}
