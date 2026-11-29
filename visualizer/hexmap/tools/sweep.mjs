// Zoom-sweep stability: zoom continuously through a range at a given device scale, read a centre crop of the drawing
// buffer after every frame, and compare each frame with the previous one scaled to the same view (so a steady map
// gives ~0). Reports the mean and the high percentile of the per-pixel luminance change, and the frames where it jumps.
//   node tools/sweep.mjs <page url> [dpr] [w0] [w1] [steps] [delay ms for far tiles]      (PLAYWRIGHT=...)
// Also reports texels of the far tile in use per device pixel at each step. Used by test/smoke.mjs as well.
import pw from '../../../tools/playwright.cjs';

export async function sweep(page, { w0 = 1.2, w1 = 5, steps = 60, cx, cy } = {}) {
  return page.evaluate(async ({ w0, w1, steps, cx, cy }) => {
    const M = window.hexmap, gl = M.B && document.getElementById('map').getContext('webgl2');
    const idle = (ms = 4000) => new Promise(r => { const t0 = performance.now(); const f = () => (M.idle() || performance.now() - t0 > ms ? r() : setTimeout(f, 30)); f(); });
    const L = M.B.fits.land, X = cx ?? (L[0] + L[2]) / 2, Y = cy ?? (L[1] + L[3]) / 2;
    const cv = document.getElementById('map'), S = Math.min(cv.width, cv.height) >> 1, ox = (cv.width - S) >> 1, oy = (cv.height - S) >> 1;
    let grab = null; M.afterFrame = g => { if (!grab) return; const b = new Uint8Array(S * S * 4); g.readPixels(ox, oy, S, S, g.RGBA, g.UNSIGNED_BYTE, b); grab(b); grab = null; };
    const capture = () => new Promise(r => { grab = r; M.setView(M.cam.cx, M.cam.cy, Math.log2(M.cam.k)); });      // redraw this exact view
    const lum = b => { const L = new Float32Array(S * S); for (let i = 0; i < S * S; i++) L[i] = 0.3 * b[i * 4] + 0.59 * b[i * 4 + 1] + 0.11 * b[i * 4 + 2]; return L; };
    M.setHexW(w0, X, Y); await idle(8000);
    let prev = lum(await capture()), prevK = M.cam.k; const out = [];
    for (let i = 1; i <= steps; i++) {
      const w = w0 * (w1 / w0) ** (i / steps); M.setHexW(w, X, Y);
      await new Promise(r => setTimeout(r, 34));          // about two frames between steps, as a continuous zoom
      const cur = lum(await capture()), r = M.cam.k / prevK, c = S / 2;      // the zoom actually applied (clamps included)
      // previous frame scaled about the centre to this view, bilinear
      const d = new Float32Array(S * S); let n = 0;
      for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
        const u = c + (x + .5 - c) / r - .5, v = c + (y + .5 - c) / r - .5, x0 = Math.floor(u), y0 = Math.floor(v);
        if (x0 < 0 || y0 < 0 || x0 >= S - 1 || y0 >= S - 1) continue;
        const fx = u - x0, fy = v - y0, k = y0 * S + x0;
        const p = (prev[k] * (1 - fx) + prev[k + 1] * fx) * (1 - fy) + (prev[k + S] * (1 - fx) + prev[k + S + 1] * fx) * fy;
        d[n++] = Math.abs(cur[y * S + x] - p);
      }
      const a = d.subarray(0, n).sort(); const mean = a.reduce((s, x) => s + x, 0) / n;
      const ft = M.FAR?.zt, td = M.farTexelsPerDevicePx ? M.farTexelsPerDevicePx() : null;
      out.push({ w: +w.toFixed(3), mean: +mean.toFixed(2), p99: +a[Math.floor(n * .99)].toFixed(1), p999: +a[Math.floor(n * .999)].toFixed(1), zt: ft, td: td && +td.toFixed(2), cellA: M.level.cellA });
      prev = cur; prevK = M.cam.k;
    }
    M.afterFrame = null;
    return out;
  }, { w0, w1, steps, cx, cy });
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const [url, dpr = '2', w0 = '1.2', w1 = '5', steps = '60', delay = '0'] = process.argv.slice(2);
  const browser = await pw.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: +dpr });
  const page = await ctx.newPage();
  if (+delay) await page.route(/\/baked\/far/, async r => { await new Promise(s => setTimeout(s, +delay)); r.continue(); });
  await page.goto(url, { waitUntil: 'load' });
  await page.waitForFunction('window.hexmap && hexmap.state.ready && hexmap.idle()', null, { timeout: 90000 });
  const r = await sweep(page, { w0: +w0, w1: +w1, steps: +steps });
  const means = r.map(x => x.mean).sort((a, b) => a - b), med = means[means.length >> 1];
  console.log(JSON.stringify({ dpr: +dpr, delay: +delay, median_mean: med, max_mean: Math.max(...means), max_p999: Math.max(...r.map(x => x.p999)),
    spikes: r.filter(x => x.mean > 3 * med + 1).map(x => [x.w, x.mean, x.p999, x.zt, x.cellA]), series: process.env.SERIES ? r.map(x => [x.w, x.mean, x.zt, x.cellA]) : undefined, td: r.filter((_, i) => i % 12 === 0).map(x => [x.w, x.td, x.zt]) }));
  await browser.close();
}
