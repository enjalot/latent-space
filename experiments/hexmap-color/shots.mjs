// Screenshots of the deployed colour study (2x), for looking at it and for contact sheets.
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node shots.mjs [--fx monet] [--sc months] [--modes dark,light] [--zooms 3,8,20,60]
//        [--n 2] [--panes '[{"enc":"months","P":{"palette":"stepped"}}]'] [--tilt 0|1] [--rot 0] [--w 1400] [--h 900] [--tag x]
//        [--full 1] (the whole page) [--hover x,y] (pointer at pane-relative x,y before the shot)
// Writes /data2/hunt-lab/hexmap-color/shots/<tag>-<fx>-<sc>-<mode>-<zoom>.png and prints console errors.
import pw from '../../tools/playwright.cjs';
import fs from 'node:fs';
const arg = (k, d) => { const i = process.argv.indexOf('--' + k); return i < 0 ? d : process.argv[i + 1]; };
const URL0 = arg('url', 'http://127.0.0.1:8800/hunt-lab/hexmap-color/');
const FX = arg('fx', 'monet'), SC = arg('sc', ''), MODES = arg('modes', 'dark,light').split(','), ZOOMS = arg('zooms', 'fit').split(',');
const N = +arg('n', 2), PANES = arg('panes', ''), TILT = arg('tilt', '0') === '1', ROT = +arg('rot', 0), TAG = arg('tag', 'shot');
const OUT = '/data2/hunt-lab/hexmap-color/shots'; fs.mkdirSync(OUT, { recursive: true });
const GPU = arg('gpu', '1') === '1';      // the GPU (ANGLE on Vulkan) by default: WebGL in software is far slower and not what a person sees
const browser = GPU ? await pw.chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] }) : await pw.launch();
const page = await (await browser.newContext({ viewport: { width: +arg('w', 1400), height: +arg('h', 900) }, deviceScaleFactor: 2 })).newPage();
const errs = []; page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errs.push(m.text()); }); page.on('pageerror', e => errs.push(String(e)));
for (const mode of MODES) for (const z of ZOOMS) {
  const st = { fx: FX, mode, n: N, tilt3d: TILT, rot: ROT };
  if (SC) st.sc = SC; if (PANES) st.panes = JSON.parse(PANES); if (arg('st', '')) Object.assign(st, JSON.parse(arg('st', '')));
  await page.goto(`${URL0}?r=${Date.now()}#${encodeURIComponent(JSON.stringify(st))}`, { waitUntil: 'load' });
  await page.waitForFunction('window.study && window.study.ready && window.study.S', null, { timeout: 60000 });
  if (z !== 'fit') await page.evaluate(w => window.study.setView({ w: +w }), z);
  const focus = arg('focus', ''); if (focus) await page.evaluate(f => { const [x, y] = f.split(',').map(Number); window.study.setView({ cx: x, cy: y }); }, focus);
  await page.waitForTimeout(TILT ? 900 : 300);
  const hv = arg('hover', ''); if (hv) { const [x, y] = hv.split(',').map(Number); const b = await page.locator('.pane canvas').first().boundingBox(); await page.mouse.move(b.x + x, b.y + y); await page.waitForTimeout(300); }
  await page.evaluate(() => window.study.frameNow());
  const f = `${OUT}/${TAG}-${FX}-${SC || 'default'}-${mode}-${z}.png`;
  if (arg('full', '0') === '1') await page.screenshot({ path: f, fullPage: true }); else await page.locator('#stage').screenshot({ path: f });
  console.log(f);
}
if (errs.length) console.log('console:', [...new Set(errs)].slice(0, 12).join('\n'));
await browser.close();
