// Contact sheets: every encoding of a question, in both modes, at five zooms, one pane each (GPU, 2x).
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node sheets.mjs [--only monet/months]
// Writes /data2/hunt-lab/hexmap-color/shots/cells/<fx>-<sc>-<mode>-<enc>-<zoom>.png; then run contact.py for the sheets.
import pw from '../../tools/playwright.cjs';
import fs from 'node:fs';
const arg = (k, d) => { const i = process.argv.indexOf('--' + k); return i < 0 ? d : process.argv[i + 1]; };
const URL0 = arg('url', 'http://127.0.0.1:8800/hunt-lab/hexmap-color/'), OUT = '/data2/hunt-lab/hexmap-color/shots/cells'; fs.mkdirSync(OUT, { recursive: true });
export const PLAN = {
  'monet/months': { zooms: ['fit', 4, 9, 20, 50], encs: [['months', { palette: 'quarters' }], ['dominant', { palette: 'maxmin', share: 'none' }], ['months', { palette: 'stepped' }], ['months', { palette: 'cyclic', stat: 'mean' }], ['vsup', {}], ['composition', { glyph: 'wedges' }], ['dither', {}], ['texture', {}], ['outline', {}], ['bivariate', { palette: 'quarters' }]] },
  'openalex/fields': { zooms: ['fit', 4, 9, 20, 50], encs: [['dominant', { palette: 'optimised' }], ['dominant', { palette: 'tableau', share: 'none' }], ['bivariate', {}], ['vsup', {}], ['composition', { glyph: 'bar' }], ['dither', {}], ['texture', {}], ['outline', {}]] },
  'bl1m/periods': { zooms: ['fit', 6, 12, 30, 70], encs: [['months', { palette: 'quarters' }], ['months', { palette: 'seq', stat: 'mean' }], ['vsup', {}], ['composition', { glyph: 'bar' }], ['dither', {}]] },
  'world/collections': { zooms: ['fit', 2, 4, 8, 20], encs: [['dominant', { palette: 'optimised' }], ['dominant', { palette: 'okabe' }], ['vsup', {}], ['dither', {}], ['outline', {}], ['highlight', {}]] },
};
const only = arg('only', '');
const browser = await pw.chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] });
const page = await (await browser.newContext({ viewport: { width: 1000, height: 640 }, deviceScaleFactor: 2 })).newPage();
const errs = new Set(); page.on('pageerror', e => errs.add(String(e)));
for (const [key, plan] of Object.entries(PLAN)) {
  if (only && key !== only) continue; const [fx, sc] = key.split('/');
  for (const mode of (arg('modes', 'dark,light')).split(',')) for (const [enc, P] of plan.encs) {
    const st = { fx, sc, mode, n: 1, panes: [{ enc, P }] };
    await page.goto(`${URL0}?r=${Date.now()}#${encodeURIComponent(JSON.stringify(st))}`, { waitUntil: 'load' });
    await page.waitForFunction('window.study && window.study.ready && window.study.S', null, { timeout: 90000 });
    for (const z of plan.zooms) {
      if (z !== 'fit') await page.evaluate(w => window.study.setView({ w: +w }), z);
      await page.waitForTimeout(150); await page.evaluate(() => window.study.frameNow());
      const tag = `${enc}${P.palette ? '.' + P.palette : ''}${P.glyph ? '.' + P.glyph : ''}${P.stat ? '.' + P.stat : ''}`;
      await page.locator('.pane').first().screenshot({ path: `${OUT}/${fx}-${sc}-${mode}-${tag}-${z}.png` });
    }
    process.stdout.write('.');
  }
  console.log(' ' + key);
}
if (errs.size) console.log('errors:', [...errs]);
await browser.close();
