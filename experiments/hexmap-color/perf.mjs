// Frame times of the deployed page on the real GPU (ANGLE on Vulkan): main-thread time of each frame drawn while a
// gesture is on (wheel ticks and a two-finger pinch), the frame that settles afterwards (2D layers redrawn), and a hover.
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node perf.mjs [--fx monet] [--n 1] [--w 9] [--tilt 0]
import pw from '../../tools/playwright.cjs';
const arg = (k, d) => { const i = process.argv.indexOf('--' + k); return i < 0 ? d : process.argv[i + 1]; };
const URL0 = arg('url', 'http://127.0.0.1:8800/hunt-lab/hexmap-color/');
const b = await pw.chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] });
const ctx = await b.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2, hasTouch: true });
const p = await ctx.newPage(), cdp = await ctx.newCDPSession(p);
const errs = []; p.on('pageerror', e => errs.push(String(e)));
const st = { fx: arg('fx', 'monet'), n: +arg('n', 1), mode: 'dark', tilt3d: arg('tilt', '0') === '1', names: arg('names', '1') === '1' };
await p.goto(`${URL0}?r=${Date.now()}#${encodeURIComponent(JSON.stringify(st))}`);
await p.waitForFunction('window.study && window.study.ready && window.study.S', null, { timeout: 60000 });
await p.evaluate(w => window.study.setView({ w }), +arg('w', 9)); await p.waitForTimeout(1200);
await p.evaluate(() => { window.__ms = []; const s = window.study; const loop = () => { window.__ms.push(s.lastMs); requestAnimationFrame(loop); }; requestAnimationFrame(loop); });
const box = await p.locator('.pane canvas.over').first().boundingBox();
const med = a => { const v = a.slice().sort((x, y) => x - y); return v.length ? +v[v.length >> 1].toFixed(2) : null; }, p95 = a => { const v = a.slice().sort((x, y) => x - y); return v.length ? +v[Math.floor(v.length * 0.95)].toFixed(2) : null; };
const grab = async () => { const v = await p.evaluate(() => { const r = window.__ms; window.__ms = []; return r; }); return [...new Set(v)]; };
await grab();
await p.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
for (let s = 0; s < 40; s++) { await p.mouse.wheel(0, s < 20 ? -40 : 40); await p.waitForTimeout(16); }
const wheel = await grab(); await p.waitForTimeout(400); const settleW = await grab();
const touch = (type, P) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: P.map(([x, y, id]) => ({ x, y, id })) });
let A = [box.x + 400, box.y + 400, 0], B = [box.x + 600, box.y + 500, 1];
await touch('touchStart', [A]); await touch('touchStart', [A, B]);
for (let s = 0; s < 40; s++) { const f = s < 20 ? 4 : -4; A = [A[0] - f, A[1] - f / 2, 0]; B = [B[0] + f, B[1] + f / 2, 1]; await touch('touchMove', [A, B]); await p.waitForTimeout(16); }
await touch('touchEnd', [A, B]); const pinch = await grab(); await p.waitForTimeout(400); const settleP = await grab();
await p.mouse.move(box.x + 300, box.y + 300); const hv = []; for (let s = 0; s < 20; s++) { await p.mouse.move(box.x + 300 + s * 9, box.y + 300 + s * 5); await p.waitForTimeout(20); } hv.push(...await grab());
console.log(JSON.stringify({ fx: st.fx, cells: await p.evaluate(() => window.study.F.n), panes: st.n, view: st.tilt3d ? '2.5D' : 'flat', w: +arg('w', 9),
  msWhileWheeling: { median: med(wheel), p95: p95(wheel) }, msWhilePinching: { median: med(pinch), p95: p95(pinch) }, settleFrameMs: Math.max(...settleW, ...settleP, 0).toFixed(1), hoverMs: med(hv) }), errs.length ? errs : '');
await b.close();
