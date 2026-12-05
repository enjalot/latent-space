// Gesture check: synthetic multi-touch (DevTools Input.dispatchTouchEvent -> pointer events) and wheel on the deployed
// page, flat and 2.5D. Asserts, to within a pixel: during a pinch the map point under the fingers' midpoint stays under
// it; lifting one finger moves nothing; panning with the remaining finger keeps the map point under it; lifting the
// last finger moves nothing; a wheel zoom keeps the map point under the pointer.
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node gesture.mjs            (exit code 1 on any failure)
import pw from '../../tools/playwright.cjs';
const URL0 = 'http://127.0.0.1:8800/hunt-lab/hexmap-color/';
const browser = await pw.chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] });
const ctx = await browser.newContext({ viewport: { width: 900, height: 800 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
const page = await ctx.newPage(), cdp = await ctx.newCDPSession(page);
let fails = 0;
const check = (name, px) => { const ok = px <= 1; if (!ok) fails++; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}: ${px.toFixed(3)} px`); };
for (const tilt of [false, true]) {
  await page.goto(`${URL0}?r=${Date.now()}#${encodeURIComponent(JSON.stringify({ fx: 'monet', sc: 'months', n: 1, tilt3d: tilt, rot: 15 }))}`);
  await page.waitForFunction('window.study && window.study.ready && window.study.S', null, { timeout: 60000 });
  await page.evaluate(() => window.study.setView({ w: 8 })); await page.waitForTimeout(tilt ? 900 : 300);
  const box = await page.locator('.pane canvas.over').first().boundingBox();
  const toMap = (x, y) => page.evaluate(([x, y]) => window.study.toMap(0, x, y), [x - box.x, y - box.y]);
  const k = async () => page.evaluate(() => window.study.st.view.w / Math.sqrt(3));
  const dist = async (m, x, y) => { const q = await toMap(x, y); return Math.hypot(q[0] - m[0], q[1] - m[1]) * await k(); };
  // touchStart / touchMove list the active points; touchEnd lists the points that lift (ids: A = 0, B = 1)
  const touch = (type, P) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: P.map(([x, y, id]) => ({ x, y, id })) });
  const frame = () => page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  const tag = tilt ? '2.5D' : 'flat';
  let A = [box.x + 300, box.y + 300, 0], B = [box.x + 480, box.y + 420, 1];
  await touch('touchStart', [A]); await touch('touchStart', [A, B]); await frame();
  const m0 = await toMap((A[0] + B[0]) / 2, (A[1] + B[1]) / 2);
  for (let s = 1; s <= 10; s++) { A = [A[0] - 6, A[1] + 2, 0]; B = [B[0] + 12, B[1] + 9, 1]; await touch('touchMove', [A, B]); }
  await frame();
  check(`${tag}: pinch keeps the start point under the moving midpoint`, await dist(m0, (A[0] + B[0]) / 2, (A[1] + B[1]) / 2));
  const mA = await toMap(A[0], A[1]);
  await touch('touchEnd', [B]); await frame();      // lift the second finger
  check(`${tag}: lifting one finger moves nothing`, await dist(mA, A[0], A[1]));
  for (let s = 1; s <= 8; s++) { A = [A[0] + 5, A[1] - 4, 0]; await touch('touchMove', [A]); }
  await frame();
  check(`${tag}: the remaining finger pans with the map under it`, await dist(mA, A[0], A[1]));
  const mEnd = await toMap(A[0], A[1]), v0 = await page.evaluate(() => ({ ...window.study.st.view }));
  await touch('touchEnd', [A]); await frame(); await page.waitForTimeout(300); await frame();
  check(`${tag}: lifting the last finger moves nothing`, await dist(mEnd, A[0], A[1]));
  const v1 = await page.evaluate(() => ({ ...window.study.st.view })); check(`${tag}: the view after settling is the view at the lift`, Math.hypot(v1.cx - v0.cx, v1.cy - v0.cy) * await k() + Math.abs(v1.w - v0.w));
  const P = [box.x + 200, box.y + 500], mw = await toMap(...P);
  await page.mouse.move(...P); for (let s = 0; s < 6; s++) await page.mouse.wheel(0, -60); await frame();
  check(`${tag}: wheel zoom keeps the point under the pointer`, await dist(mw, ...P));
}
await browser.close();
process.exit(fails ? 1 : 0);
