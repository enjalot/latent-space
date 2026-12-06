// Gesture check on the served page (ported from experiments/hexmap-color/gesture.mjs): GPU Chromium, synthetic touch
// through DevTools, wheel. Exit code 1 on any failure.
//  1. Anchoring, to within a pixel: during a pinch the map point under the fingers' midpoint stays under it; lifting one
//     finger moves nothing; the remaining finger pans with the map under it; lifting the last finger moves nothing; a
//     wheel zoom keeps the point under the pointer.
//  2. Nothing changes on release: the frame just before the last finger lifts (or the last wheel tick) and the frame
//     500 ms later are the same picture (mean difference under 0.25 of 255, fewer than 0.3% of pixels differing by more
//     than 24). The area is loaded first (the page is idle), so arriving data cannot be mistaken for a settle pass.
//  3. During a slow pinch no name or text cell changes type size by more than a pixel between consecutive draws.
//   PLAYWRIGHT=<folder> node test/gesture.mjs [--url http://127.0.0.1:8800/hunt-lab/hexmap-next/] [--dpr 2,3] [--modes dark,light]
//     [--pictures monet104] [--text openalex] [--dump <dir>] (frames before and after a release, as PNG)
import pw from '../../../tools/playwright.cjs';
import zlib from 'node:zlib';
const A = Object.fromEntries(process.argv.slice(2).reduce((a, x, i, v) => (x.startsWith('--') ? [...a, [x.slice(2), v[i + 1]?.startsWith('--') || v[i + 1] === undefined ? '1' : v[i + 1]]] : a), []));
const URL0 = A.url || 'http://127.0.0.1:8800/hunt-lab/hexmap-next/';
const browser = await pw.chromium.launch({ executablePath: pw.headlessShell(), args: A.soft ? pw.SOFTWARE_GL : ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] });
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}: ${detail}`); };

function decode(png) {      // PNG -> greyscale (inflate the IDAT stream, undo the filters)
  const W = png.readUInt32BE(16), H = png.readUInt32BE(20), ch = png[25] === 6 ? 4 : 3;
  let o = 8; const idat = []; while (o < png.length) { const len = png.readUInt32BE(o), type = png.toString('ascii', o + 4, o + 8); if (type === 'IDAT') idat.push(png.subarray(o + 8, o + 8 + len)); o += 12 + len; }
  const raw = zlib.inflateSync(Buffer.concat(idat)), bpr = W * ch, out = new Uint8Array(W * H), prev = new Uint8Array(bpr), cur = new Uint8Array(bpr);
  for (let y = 0; y < H; y++) {
    const f = raw[y * (bpr + 1)], row = raw.subarray(y * (bpr + 1) + 1, (y + 1) * (bpr + 1));
    for (let x = 0; x < bpr; x++) { const a = x >= ch ? cur[x - ch] : 0, b = prev[x], c = x >= ch ? prev[x - ch] : 0; let v = row[x];
      if (f === 1) v += a; else if (f === 2) v += b; else if (f === 3) v += (a + b) >> 1; else if (f === 4) { const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c); v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c; }
      cur[x] = v & 255; }
    for (let x = 0; x < W; x++) out[y * W + x] = (cur[x * ch] * 0.3 + cur[x * ch + 1] * 0.59 + cur[x * ch + 2] * 0.11) | 0;
    prev.set(cur);
  }
  return out;
}
const diffBox = (a, b) => { const W = 900 * 3; const rows = new Map(); for (let i = 0; i < a.length; i++) if (Math.abs(a[i] - b[i]) > 24) { const y = Math.floor(i / (a.length / (620 * (a.length > 900 * 620 * 5 ? 3 : 2)))); rows.set(y >> 4, (rows.get(y >> 4) || 0) + 1); } return [...rows.entries()].sort((p, q) => q[1] - p[1]).slice(0, 10); };
const same = (a, b) => { let s = 0, big = 0; for (let i = 0; i < a.length; i++) { const d = Math.abs(a[i] - b[i]); s += d; if (d > 24) big++; } const mean = s / a.length, frac = big / a.length; return [mean < 0.25 && frac < 0.003, `mean ${mean.toFixed(3)}, ${(100 * frac).toFixed(3)}% of pixels`]; };

for (const dpr of (A.dpr || '2,3').split(',').map(Number)) for (const mode of (A.modes || 'dark,light').split(',')) {
  const ctx = await browser.newContext({ viewport: { width: 900, height: 760 }, deviceScaleFactor: dpr, hasTouch: true, colorScheme: mode });
  await ctx.addInitScript(() => { try { localStorage.setItem('hexmap.panel', '0'); } catch {} });
  await ctx.addInitScript(() => addEventListener('DOMContentLoaded', () => { const st = document.createElement('style'); st.textContent = '#hint,#tip{visibility:hidden!important}'; document.head.append(st); }));      // the start hint fades on its own; the hover card (#tip) fills in as its pictures arrive: it is not the map
  const page = await ctx.newPage(), cdp = await ctx.newCDPSession(page);
  page.on('pageerror', e => { fails++; console.log('FAIL page error: ' + String(e).slice(0, 200)); });
  const frame = () => page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  const touch = (type, P) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: P.map(([x, y, id]) => ({ x, y, id })) });
  let lastPng = null; const grab = async () => decode(lastPng = await page.screenshot({ clip: { x: 0, y: 60, width: 900, height: 620 } }));
  const idle = () => page.waitForFunction('hexmap.idle()', null, { timeout: 90000 }).catch(() => console.log('     (not idle after 90 s)'));
  const toMap = (x, y) => page.evaluate(([x, y]) => hexmap.toMap(x, y), [x, y]);
  const dist = async (m, x, y) => { const q = await toMap(x, y), k = await page.evaluate(() => hexmap.cam.k); return Math.hypot(q[0] - m[0], q[1] - m[1]) * k; };
  const px = (name, d) => check(name, d <= 1, `${d.toFixed(3)} px`);
  async function open(map, w) {
    await page.goto(`${URL0}?r=${Date.now()}#map=${map}`, { waitUntil: 'load' });
    await page.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 90000 }); await idle();
    await page.evaluate(w => { const c = hexmap.B.clusters.slice().sort((a, b) => b.n_cells - a.n_cells)[0], l = hexmap.B.labels.find(l => l.kind === 'cluster' && l.id === c.id); hexmap.setHexW(w, l ? l.x : c.label[0], l ? l.y : c.label[1]); }, w);
    await page.waitForTimeout(300); await idle(); await page.waitForTimeout(300);
  }
  const tag = `${A.pictures || 'monet104'} ${mode} ${dpr}x`;
  // 1, 2: pinch, lift one finger, pan, lift; wheel
  await open(A.pictures || 'monet104', 9);
  let P = [330, 380, 0], Q = [470, 470, 1];
  await touch('touchStart', [P]); await touch('touchStart', [P, Q]); await frame();
  const m0 = await toMap((P[0] + Q[0]) / 2, (P[1] + Q[1]) / 2);
  for (let s = 1; s <= 10; s++) { P = [P[0] - 5, P[1] + 2, 0]; Q = [Q[0] + 9, Q[1] + 7, 1]; await touch('touchMove', [P, Q]); }
  await frame();
  px(`${tag}: pinch keeps the start point under the moving midpoint`, await dist(m0, (P[0] + Q[0]) / 2, (P[1] + Q[1]) / 2));
  const mP = await toMap(P[0], P[1]);
  await touch('touchEnd', [Q]); await frame();
  px(`${tag}: lifting one finger moves nothing`, await dist(mP, P[0], P[1]));
  for (let s = 1; s <= 8; s++) { P = [P[0] + 5, P[1] - 4, 0]; await touch('touchMove', [P]); }
  await frame();
  px(`${tag}: the remaining finger pans with the map under it`, await dist(mP, P[0], P[1]));
  await idle(); await frame();      // data for the new view is in: what follows can only be a settle pass
  const before = await grab(), beforePng = lastPng, mEnd = await toMap(P[0], P[1]);
  await touch('touchEnd', [P]); await page.waitForTimeout(500); await frame();
  px(`${tag}: lifting the last finger moves nothing`, await dist(mEnd, P[0], P[1]));
  const after = await grab(); check(`${tag}: the picture after release is the picture before it (pinch, then pan)`, ...same(before, after));
  if (A.dump) { const fs = await import('node:fs'); fs.writeFileSync(`${A.dump}/rel-${mode}-${dpr}-a.png`, beforePng); fs.writeFileSync(`${A.dump}/rel-${mode}-${dpr}-b.png`, lastPng); }
  const W0 = [250, 520], mw = await toMap(...W0);
  await page.mouse.move(...W0); for (let s = 0; s < 6; s++) await page.mouse.wheel(0, -60); await frame();
  px(`${tag}: wheel zoom keeps the point under the pointer`, await dist(mw, ...W0));
  await idle(); await frame(); const bw = await grab(), bwPng = lastPng; await page.waitForTimeout(500); await frame();
  check(`${tag}: the picture after a wheel burst stops is unchanged`, ...same(bw, await grab()));
  if (A.dump) { const fs = await import('node:fs'); fs.writeFileSync(`${A.dump}/wheel-${mode}-${dpr}-a.png`, bwPng); fs.writeFileSync(`${A.dump}/wheel-${mode}-${dpr}-b.png`, lastPng); }
  // 3: type sizes during a slow pinch: names on the picture map (3 to 30 px), text cells (40 to 140 px)
  for (const [map, w0, steps, f] of [[A.pictures || 'monet104', 3, 40, 1.06], [A.text || 'openalex', 40, 36, 1.035]]) {
    await open(map, w0);
    let a = [420, 400, 0], b = [460, 420, 1], prev = new Map(), worst = 0, at = '';
    await touch('touchStart', [a]); await touch('touchStart', [a, b]);
    for (let s = 0; s < steps; s++) {
      const L = Math.hypot(b[0] - a[0], b[1] - a[1]), d = L * (f - 1) / 2, ux = (b[0] - a[0]) / L, uy = (b[1] - a[1]) / L;
      a = [a[0] - ux * d, a[1] - uy * d, 0]; b = [b[0] + ux * d, b[1] + uy * d, 1];
      await page.evaluate(() => { globalThis.__labelLog = []; }); await touch('touchMove', [a, b]); await frame();
      let cur = null;
      for (const [id, sz] of await page.evaluate(() => globalThis.__labelLog)) {
        if (id === '#') { if (cur) prev = cur; cur = new Map(); continue; }
        if (!cur) cur = new Map(); cur.set(id, sz);
        if (prev.has(id)) { const dd = Math.abs(sz - prev.get(id)); if (dd > worst) { worst = dd; at = `${id} at ${(await page.evaluate(() => Math.sqrt(3) * hexmap.cam.k)).toFixed(1)} px`; } }
      }
      if (cur) prev = cur;
    }
    await touch('touchEnd', [a, b]); await page.evaluate(() => { delete globalThis.__labelLog; });
    check(`${map} ${mode} ${dpr}x: type sizes between consecutive draws of a slow pinch`, worst <= 1, `largest change ${worst.toFixed(2)} px${at ? ' (' + at + ')' : ''}`);
  }
  await ctx.close();
}
await browser.close();
process.exit(fails ? 1 : 0);
