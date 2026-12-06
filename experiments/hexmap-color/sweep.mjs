// Crawl check (after the first study's sweep.mjs): step the zoom 3% at a time and compare each frame with the previous
// one scaled about the centre. What is anchored to the map lines up after scaling, so the residual stays low and smooth;
// a pattern, dither or glyph that slides, swims or changes phase with zoom shows as a high or spiky residual.
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node sweep.mjs [--fx openalex] [--sc fields] [--encs texture,dither,composition,outline,dominant] [--from 2] [--to 60]
// Names off (text keeps its screen size by design). Prints per encoding the median and largest step residual (mean
// luminance difference 0..255, central 70% of the pane) and any spikes (3x the median and 1.8x both neighbours).
import pw from '../../tools/playwright.cjs';
const arg = (k, d) => { const i = process.argv.indexOf('--' + k); return i < 0 ? d : process.argv[i + 1]; };
const URL0 = arg('url', 'http://127.0.0.1:8800/hunt-lab/hexmap-color/');
const ENCS = arg('encs', 'dominant,texture,dither,composition,outline').split(','), FX = arg('fx', 'openalex'), SC = arg('sc', 'fields');
const W0 = +arg('from', 2), W1 = +arg('to', 60), STEP = +arg('step', 1.03);
const browser = await pw.chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] });
const page = await (await browser.newContext({ viewport: { width: 1000, height: 700 }, deviceScaleFactor: 2 })).newPage();
for (const enc of ENCS) {
  const st = { fx: FX, sc: SC, n: 1, names: false, mode: arg('mode', 'dark'), panes: [{ enc, P: enc === 'composition' ? { glyph: arg('glyph', 'wedges') } : {} }] };
  await page.goto(`${URL0}?r=${Date.now()}#${encodeURIComponent(JSON.stringify(st))}`, { waitUntil: 'load' });
  await page.waitForFunction('window.study && window.study.ready && window.study.S', null, { timeout: 60000 });
  const out = await page.evaluate(async ({ W0, W1, STEP }) => {
    const s = window.study, F = s.F, cv = document.querySelector('.pane canvas.base'), g = cv.getContext('2d');
    const cx = (F.box[0] + F.box[2]) / 2, cy = (F.box[1] + F.box[3]) / 2, res = []; let prev = null, pw = 0;
    for (let w = W0; w <= W1; w *= STEP) {
      s.setView({ cx, cy, w }); s.frameNow();
      const W = cv.width, H = cv.height, d = g.getImageData(0, 0, W, H).data, L = new Float32Array(W * H);
      for (let i = 0, j = 0; i < d.length; i += 4, j++) L[j] = 0.3 * d[i] + 0.59 * d[i + 1] + 0.11 * d[i + 2];
      if (prev) { const f = w / pw; let sum = 0, n = 0;
        for (let y = Math.round(H * 0.15); y < H * 0.85; y += 3) for (let x = Math.round(W * 0.15); x < W * 0.85; x += 3) { const px = Math.round((x - W / 2) / f + W / 2), py = Math.round((y - H / 2) / f + H / 2); sum += Math.abs(L[y * W + x] - prev[py * W + px]); n++; }
        res.push([+w.toFixed(2), +(sum / n).toFixed(2)]); }
      prev = L; pw = w;
    }
    return res;
  }, { W0, W1, STEP });
  const v = out.map(r => r[1]).sort((a, b) => a - b), med = v[v.length >> 1], max = out.reduce((a, b) => (b[1] > a[1] ? b : a));
  const spikes = out.filter((r, i) => i > 0 && i < out.length - 1 && r[1] > 3 * med + 3 && r[1] > 1.8 * Math.max(out[i - 1][1], out[i + 1][1]));
  console.log(`${enc.padEnd(12)} ${FX}/${SC}: steps ${out.length}, median residual ${med}, largest ${max[1]} at ${max[0]} px, spikes ${spikes.length ? JSON.stringify(spikes) : 'none'}`);
}
await browser.close();
