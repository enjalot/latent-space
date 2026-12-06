// Gesture check on the deployed page (GPU Chromium, synthetic touch through DevTools, wheel, slider). Exit code 1 on
// any failure.
//  1. Anchoring, flat and 2.5D, to within a pixel: during a pinch the map point under the fingers' midpoint stays under
//     it; lifting one finger moves nothing; the remaining finger pans with the map under it; lifting the last finger
//     moves nothing; a wheel zoom keeps the point under the pointer.
//  2. Nothing changes on release: the frame just before the last finger lifts (or the last wheel tick, or the last
//     slider step) and the frame 500 ms later are the same picture (mean difference under 0.25 of 255, fewer than
//     0.3% of pixels differing by more than 24).
//  3. During a slow pinch, no name or text cell changes type size by more than a pixel between consecutive draws.
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node gesture.mjs
import pw from '../../tools/playwright.cjs';
import zlib from 'node:zlib';
const URL0 = 'http://127.0.0.1:8800/hunt-lab/hexmap-color/';
const browser = await pw.chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] });
const ctx = await browser.newContext({ viewport: { width: 900, height: 800 }, deviceScaleFactor: 2, hasTouch: true });
const page = await ctx.newPage(), cdp = await ctx.newCDPSession(page);
let fails = 0;
const check = (name, ok, detail) => { if (!ok) fails++; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}: ${detail}`); };
const frame = () => page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
// touchStart / touchMove list the active points; touchEnd lists the points that lift (ids: A = 0, B = 1)
const touch = (type, P) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: P.map(([x, y, id]) => ({ x, y, id })) });
async function open(st, w) {
  await page.goto(`${URL0}?r=${Date.now()}#${encodeURIComponent(JSON.stringify({ n: 1, ...st }))}`);
  await page.waitForFunction('window.study && window.study.ready && window.study.S', null, { timeout: 60000 });
  await page.evaluate(w => window.study.setView({ w }), w); await page.waitForTimeout(st.tilt3d ? 900 : 400); await frame();
  return page.locator('.pane canvas.over').first().boundingBox();
}
// a PNG screenshot of the pane, decoded to greyscale (no dependencies: inflate the IDAT stream, undo the filters)
async function grab() {
  const png = await page.locator('.pane').first().screenshot(), W = png.readUInt32BE(16), H = png.readUInt32BE(20), ch = png[25] === 6 ? 4 : 3;
  let o = 8, idat = []; while (o < png.length) { const len = png.readUInt32BE(o), type = png.toString('ascii', o + 4, o + 8); if (type === 'IDAT') idat.push(png.subarray(o + 8, o + 8 + len)); o += 12 + len; }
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
const same = (a, b) => { let s = 0, big = 0; for (let i = 0; i < a.length; i++) { const d = Math.abs(a[i] - b[i]); s += d; if (d > 24) big++; } const mean = s / a.length, frac = big / a.length; return [mean < 0.25 && frac < 0.003, `mean ${mean.toFixed(3)}, ${(100 * frac).toFixed(3)}% of pixels`]; };

for (const tilt of [false, true]) {
  const tag = tilt ? '2.5D' : 'flat', box = await open({ fx: 'monet', sc: 'months', tilt3d: tilt, rot: 15 }, 8);
  const toMap = (x, y) => page.evaluate(([x, y]) => window.study.toMap(0, x, y), [x - box.x, y - box.y]);
  const k = () => page.evaluate(() => window.study.st.view.w / Math.sqrt(3));
  const dist = async (m, x, y) => { const q = await toMap(x, y); return Math.hypot(q[0] - m[0], q[1] - m[1]) * await k(); };
  const px = async (name, d) => check(name, d <= 1, `${d.toFixed(3)} px`);
  let A = [box.x + 300, box.y + 300, 0], B = [box.x + 480, box.y + 420, 1];
  await touch('touchStart', [A]); await touch('touchStart', [A, B]); await frame();
  const m0 = await toMap((A[0] + B[0]) / 2, (A[1] + B[1]) / 2);
  for (let s = 1; s <= 10; s++) { A = [A[0] - 6, A[1] + 2, 0]; B = [B[0] + 12, B[1] + 9, 1]; await touch('touchMove', [A, B]); }
  await frame();
  await px(`${tag}: pinch keeps the start point under the moving midpoint`, await dist(m0, (A[0] + B[0]) / 2, (A[1] + B[1]) / 2));
  const mA = await toMap(A[0], A[1]);
  await touch('touchEnd', [B]); await frame();
  await px(`${tag}: lifting one finger moves nothing`, await dist(mA, A[0], A[1]));
  for (let s = 1; s <= 8; s++) { A = [A[0] + 5, A[1] - 4, 0]; await touch('touchMove', [A]); }
  await frame();
  await px(`${tag}: the remaining finger pans with the map under it`, await dist(mA, A[0], A[1]));
  await page.waitForTimeout(150); await frame();
  const before = await grab(), mEnd = await toMap(A[0], A[1]);
  await touch('touchEnd', [A]); await page.waitForTimeout(500); await frame();
  await px(`${tag}: lifting the last finger moves nothing`, await dist(mEnd, A[0], A[1]));
  check(`${tag}: the picture after release is the picture before it (pinch, then pan)`, ...same(before, await grab()));
  const P = [box.x + 200, box.y + 500], mw = await toMap(...P);
  await page.mouse.move(...P); for (let s = 0; s < 6; s++) await page.mouse.wheel(0, -60); await frame();
  await px(`${tag}: wheel zoom keeps the point under the pointer`, await dist(mw, ...P));
  await page.waitForTimeout(60); await frame(); const bw = await grab(); await page.waitForTimeout(500); await frame();
  check(`${tag}: the picture after a wheel burst stops is unchanged`, ...same(bw, await grab()));
  const sl = await page.locator('#zoom').boundingBox();
  await page.mouse.move(sl.x + sl.width * 0.45, sl.y + sl.height / 2); await page.mouse.down();
  for (let s = 1; s <= 10; s++) await page.mouse.move(sl.x + sl.width * (0.45 + s * 0.012), sl.y + sl.height / 2);
  await frame(); await page.waitForTimeout(60); await frame(); const bs = await grab(); await page.mouse.up(); await page.waitForTimeout(500); await frame();
  check(`${tag}: the picture after a slider drag stops is unchanged`, ...same(bs, await grab()));
}
// label sizes during a slow pinch: names (MONET, 3 to 30 px) and text cells (OpenAlex, 40 to 90 px)
for (const [fx, w0, steps, f] of [['monet', 3, 40, 1.06], ['openalex', 40, 30, 1.03]]) {
  const box = await open({ fx, tilt3d: false }, w0);
  let A = [box.x + 400, box.y + 400, 0], B = [box.x + 440, box.y + 420, 1], prev = new Map(), worst = 0, at = '';
  await touch('touchStart', [A]); await touch('touchStart', [A, B]);
  for (let s = 0; s < steps; s++) {
    const d = Math.hypot(B[0] - A[0], B[1] - A[1]) * (f - 1) / 2, ux = (B[0] - A[0]) / Math.hypot(B[0] - A[0], B[1] - A[1]), uy = (B[1] - A[1]) / Math.hypot(B[0] - A[0], B[1] - A[1]);
    A = [A[0] - ux * d, A[1] - uy * d, 0]; B = [B[0] + ux * d, B[1] + uy * d, 1];
    await page.evaluate(() => { globalThis.__labelLog = []; }); await touch('touchMove', [A, B]); await frame();
    // each draw starts with '#' and logs every label once: compare a label with the draw just before (a wait can hold several)
    let cur = null;
    for (const [id, sz] of await page.evaluate(() => globalThis.__labelLog)) {
      if (id === '#') { if (cur) prev = cur; cur = new Map(); continue; }
      if (!cur) cur = new Map(); cur.set(id, sz);
      if (prev.has(id)) { const dd = Math.abs(sz - prev.get(id)); if (dd > worst) { worst = dd; at = `${id} at ${(await page.evaluate(() => window.study.st.view.w)).toFixed(1)} px`; } }
    }
    if (cur) prev = cur;
  }
  await touch('touchEnd', [A, B]); await page.evaluate(() => { delete globalThis.__labelLog; });
  check(`${fx}: type sizes between consecutive draws of a slow pinch`, worst <= 1, `largest change ${worst.toFixed(2)} px${at ? ' (' + at + ')' : ''}`);
}
await browser.close();
process.exit(fails ? 1 : 0);
