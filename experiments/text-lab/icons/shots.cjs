// Screenshots of the icons gallery in headless Chromium (software GL). Reads the page from the LAN static server.
//   source ~/.nvm/nvm.sh && NODE_PATH=/data2/hunt-lab/text/icons/node/node_modules node experiments/text-lab/icons/shots.cjs [out dir]
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core>
const fs = require('fs'), path = require('path'), os = require('os');
const OUT = process.argv[2] || '/data2/hunt-lab/text/icons/screenshots';
const URL = process.env.ICONS_URL || 'http://gsv.local:8800/hunt-lab/text-lab/icons/index.html';
(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const dir = path.join(os.homedir(), '.cache/ms-playwright'), shell = fs.readdirSync(dir).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
  const browser = await chromium.launch({ executablePath: path.join(dir, shell, 'chrome-headless-shell-linux64/chrome-headless-shell'), args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 }, deviceScaleFactor: 1 });
  const errors = []; page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); }); page.on('pageerror', e => errors.push(String(e)));
  await page.goto(URL, { waitUntil: 'load' }); await page.waitForFunction('window.__ready === true', null, { timeout: 60000 }); await page.waitForTimeout(1500);
  const shot = async (name, sel) => { const el = sel ? await page.$(sel) : null; if (el) { await el.scrollIntoViewIfNeeded(); await page.waitForTimeout(400); await el.screenshot({ path: `${OUT}/${name}.png` }); } else await page.screenshot({ path: `${OUT}/${name}.png` }); console.log('wrote', name); };
  // layout shift check: the positions of the bar's controls and of the first card before and after changing every control
  const boxes = () => page.evaluate(() => [...document.querySelectorAll('#bar .group, #grid .card:nth-child(1), #grid .card:nth-child(4), #scores, #world')].map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top + scrollY), Math.round(r.width), Math.round(r.height)]; }));
  await page.evaluate(() => scrollTo(0, 0)); const before = await boxes();
  await shot('01-top'); await shot('18-real-openalex-sub', '#real-grid'); await shot('19-real-tables', '.tablebox.real'); await page.click('[data-rds="wikipedia"]'); await page.click('[data-rlv="fine"]'); await page.waitForTimeout(300); await shot('20-real-wikipedia-fine', '#real-grid'); await page.click('[data-rlv="top"]'); await page.waitForTimeout(300); await shot('21-real-wikipedia-top', '#real-grid');
  await shot('02-cards-l1', '#grid');
  await page.click('[data-level="l2"]'); await page.waitForTimeout(300); await shot('03-cards-l2', '#grid');
  await page.click('[data-filter="abstract"]'); await page.waitForTimeout(300); await shot('04-cards-l2-abstract', '#grid');
  await page.selectOption('#arm', 'pair-field.pool'); await page.waitForTimeout(300); await shot('05-cards-l2-pairs', '#grid');
  await page.selectOption('#arm', 'dedupe.pool'); await page.click('[data-filter="all"]'); await page.click('[data-level="topic"]'); await page.click('#next'); await page.waitForTimeout(300); await shot('06-cards-topic', '#grid');
  await page.evaluate(() => scrollTo(0, 0)); await page.waitForTimeout(200); const after = await boxes(); const moved = before.filter((b, i) => JSON.stringify(b) !== JSON.stringify(after[i])).length;
  before.forEach((b, i) => { if (JSON.stringify(b) !== JSON.stringify(after[i])) console.log('  moved box', i, b, '->', after[i]); }); console.log('layout: boxes compared', before.length, 'moved after changing level, filter, method and page:', moved);
  await page.click('[data-level="l2"]'); await page.waitForTimeout(300);
  await shot('07-scores', '.tablebox'); await shot('08-fails', '#fail-grid');
  await shot('09-gl-sizes', '#gl-sizes'); await shot('10-gl-world-msdf', '#gl-world');
  await page.click('[data-atlas="b32"]'); await page.waitForTimeout(500); await shot('11-gl-world-bitmap32', '#gl-world');
  await page.click('[data-atlas="b64"]'); await page.waitForTimeout(500); await shot('12-gl-world-bitmap64', '#gl-world');
  await page.click('[data-atlas="msdf"]'); await page.$eval('#turn', e => { e.value = 70; e.dispatchEvent(new Event('input')); }); await page.waitForTimeout(500); await shot('13-gl-world-msdf-turn70', '#gl-world');
  await shot('14-atlas', '#atlas-imgs'); await shot('15-sources', '#concepts');
  await page.evaluate(() => scrollTo(0, 0)); await page.screenshot({ path: `${OUT}/16-full.png`, fullPage: true });
  await page.setViewportSize({ width: 420, height: 900 }); await page.waitForTimeout(500); await page.screenshot({ path: `${OUT}/17-phone-top.png` });
  const gl = await page.evaluate(() => { const c = document.createElement('canvas').getContext('webgl2'); const e = c.getExtension('WEBGL_debug_renderer_info'); return e ? c.getParameter(e.UNMASKED_RENDERER_WEBGL) : 'unknown'; });
  console.log('GL renderer:', gl); console.log('console errors:', errors.length, errors.slice(0, 5));
  await browser.close();
})();
