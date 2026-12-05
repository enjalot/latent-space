// Screenshots of the design study page, headless at 2x, for review and the contact sheets.
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node shots.mjs [--themes a,b] [--fx monet,bl1m] [--zooms patch,2.7,6,14,40,300]
//        [--hl] [--url http://127.0.0.1:8800/hunt-lab/hexmap-design/] [--out /data2/hunt-lab/hexmap-design/shots] [--page] [--sheet]
// Writes <out>/<theme>-<fx>-<zoom>[-hl].png (the map pane only), and with --sheet a contact sheet per theme and fixture
// (the zoom series in a row, via contact.py), with --page the whole page and the timeline.
import pw from '../../tools/playwright.cjs';
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';

const arg = (k, d) => { const i = process.argv.indexOf('--' + k); return i < 0 ? d : (process.argv[i + 1] && !process.argv[i + 1].startsWith('--') ? process.argv[i + 1] : true); };
const URL0 = arg('url', 'http://127.0.0.1:8800/hunt-lab/hexmap-design/');
const OUT = arg('out', '/data2/hunt-lab/hexmap-design/shots'); mkdirSync(OUT, { recursive: true });
const THEMES = String(arg('themes', 'deep-field,atlas,current')).split(',');
const FXS = String(arg('fx', 'monet,bl1m,openalex,audio')).split(',');
const COL = arg('col', 'density');      // 'picture': the pictures' own colour (picture maps)
// the BL patch is small (446 cells): its whole-patch view is already about 14 px, so its series starts further out
const ZOOMS_OF = fx => String(arg('zooms', fx === 'bl1m' ? '2.7,6,patch,40,120,300' : fx === 'openalex' || fx === 'audio' ? 'patch,20,40,80,160,300' : 'patch,2.7,6,14,40,300')).split(',');
const HL = !!arg('hl', false);
const W = +arg('width', 1500), H = +arg('height', 900);

const browser = await pw.launch();
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const errors = [];
page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)); });
page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
const settle = async () => { await page.evaluate(() => new Promise(r => { window.study.frameNow(); requestAnimationFrame(() => requestAnimationFrame(r)); })); await page.waitForTimeout(120); };

for (const fx of FXS) for (const th of THEMES) {
  await page.goto(`${URL0}?r=${Date.now()}#theme=${th}&fx=${fx}${HL ? '&hl=1' : ''}${COL === 'picture' ? '&col=pic' : COL === 'raw' ? '&col=raw' : ''}`, { waitUntil: 'load' });
  await page.waitForFunction('window.study && window.study.ready && window.study.F', null, { timeout: 60000 });
  await page.evaluate(() => document.fonts.ready);
  await page.evaluate(() => Promise.all([window.study.F.loadMembers(), window.study.F.titlesP]));
  const files = [];
  for (const z of ZOOMS_OF(fx)) {
    await page.evaluate(z => {
      const s = window.study, F = s.F, P = s.PRESETS;
      if (z === 'patch') s.setView(P[0].view());
      else if (+z >= 200 || (F.kind !== 'pictures' && +z >= 20)) { const v = P[5].view(); s.setView({ ...v, w: +z }); }
      else { const v = P[4].view(); s.setView({ cx: v.cx, cy: v.cy, w: +z }); }
    }, z);
    await settle();
    const f = `${OUT}/${th}-${fx}-${z}${HL ? '-hl' : ''}${COL === 'picture' ? '-pic' : COL === 'raw' ? '-raw' : ''}.png`;
    await page.locator('.pane').first().screenshot({ path: f }); files.push(f);
  }
  if (arg('sheet', false)) execFileSync('/data2/hunt-lab/cluster/venv/bin/python', [new URL('./contact.py', import.meta.url).pathname, `${OUT}/contact-${th}-${fx}${HL ? '-hl' : ''}${COL === 'picture' ? '-pic' : COL === 'raw' ? '-raw' : ''}.png`, ...files], { stdio: 'inherit' });
  console.log(fx, th, 'ok', JSON.stringify(await page.evaluate(() => window.study.stats())));
}
if (arg('page', false)) {
  await page.goto(`${URL0}?r=${Date.now()}#theme=deep-field&cmp=deep-field,atlas&fx=openalex&w=90&x=-692.82&y=1071`, { waitUntil: 'load' });
  await page.waitForFunction('window.study && window.study.ready && window.study.F', null, { timeout: 60000 });
  await page.evaluate(() => document.fonts.ready); await settle(); await page.waitForTimeout(400);
  await page.screenshot({ path: `${OUT}/page-compare.png` });
  await page.locator('#timeline-sec').screenshot({ path: `${OUT}/timeline-compare.png` });
  await page.screenshot({ path: `${OUT}/page-full.png`, fullPage: true });
}
console.log(errors.length ? 'ERRORS ' + JSON.stringify(errors.slice(0, 10)) : 'no errors');
await browser.close();
