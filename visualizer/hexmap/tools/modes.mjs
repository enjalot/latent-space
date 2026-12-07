// Screenshots of the served page in both modes (Deep field, Atlas) at given zooms, on the GPU (ANGLE on Vulkan), for
// review sheets and quick looks. Prints one JSON line per shot (file, frame ms, errors).
//   PLAYWRIGHT=<folder> node tools/modes.mjs --url http://127.0.0.1:8800/hunt-lab/hexmap-next/ --maps monet104,openalex,audioxl
//     [--zooms 1,4,16,80] (hexagon width px; 0 = whole map) [--modes dark,light] [--dpr 2] [--size 1280x800] [--out dir]
//     frame ms: main-thread script per frame (hexmap.cpu) while panning, and while zooming 1.5% a frame
//     [--at x,y] (map point; default: the fullest region's label) [--hash 'extra=1'] [--panel 0|1] [--soft] (SwiftShader)
import pw from '../../../tools/playwright.cjs';
import { mkdirSync } from 'node:fs';
const A = Object.fromEntries(process.argv.slice(2).reduce((a, x, i, v) => (x.startsWith('--') ? [...a, [x.slice(2), v[i + 1]?.startsWith('--') || v[i + 1] === undefined ? '1' : v[i + 1]]] : a), []));
const URL0 = A.url || 'http://127.0.0.1:8800/hunt-lab/hexmap-next/', OUT = A.out || '/data2/hunt-lab/hexmap/viewer-v2/shots';
const maps = (A.maps || 'monet104').split(','), zooms = (A.zooms || '0,4,16,80').split(',').map(Number), modes = (A.modes || 'dark,light').split(','), dpr = +(A.dpr || 2);
const [Wd, Hd] = (A.size || '1280x800').split('x').map(Number);
mkdirSync(OUT, { recursive: true });
const browser = await pw.chromium.launch({ executablePath: pw.headlessShell(), args: A.soft ? pw.SOFTWARE_GL : ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] });
for (const mode of modes) {
  const ctx = await browser.newContext({ viewport: { width: Wd, height: Hd }, deviceScaleFactor: dpr, colorScheme: mode, hasTouch: Wd < 700, isMobile: Wd < 700 }); await ctx.addInitScript(m => { try { localStorage.setItem('hexmap.appearance', m); } catch {} }, mode);      // the mode by its stored choice
  await ctx.addInitScript(p => { try { localStorage.setItem('hexmap.panel', p); } catch {} }, A.panel ?? '0');
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 300)); });
  for (const map of maps) {
    await page.goto(`${URL0}?r=${Date.now()}#map=${map}${A.hash ? '&' + A.hash : ''}`, { waitUntil: 'load' });
    await page.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 90000 });
    await page.waitForFunction('hexmap.idle()', null, { timeout: 90000 }).catch(() => errors.push('not idle at start'));
    const at = A.at ? A.at.split(',').map(Number) : await page.evaluate(() => { const c = hexmap.B.clusters.slice().sort((a, b) => b.n_cells - a.n_cells)[0], l = hexmap.B.labels.find(l => l.kind === 'cluster' && l.id === c.id); return [l ? l.x : c.label[0], l ? l.y : c.label[1]]; });
    for (const w of zooms) {
      await page.evaluate(([w, x, y]) => { if (!w) hexmap.flyTo(hexmap.fitBox(hexmap.B.cells.land, 1.04), 1); else hexmap.setHexW(w, x, y); }, [w, ...at]);
      await page.waitForTimeout(300);
      await page.waitForFunction('hexmap.idle()', null, { timeout: 90000 }).catch(() => errors.push(`not idle at ${w}`));
      await page.waitForTimeout(400);
      const cpu = await page.evaluate(() => { hexmap.cpu.length = 0; return null; });
      for (let i = 0; i < 20; i++) await page.evaluate(() => new Promise(r => { hexmap.setView(hexmap.cam.cx + 0.3 / hexmap.cam.k, hexmap.cam.cy, Math.log2(hexmap.cam.k)); requestAnimationFrame(() => r()); }));
      const ms = await page.evaluate(() => { const v = hexmap.cpu.slice().sort((a, b) => a - b); return { med: +v[v.length >> 1]?.toFixed(2), p95: +v[Math.floor(v.length * 0.95)]?.toFixed(2) }; });
      // a zoom in and out by 1.5% a frame (every frame a new layout step for text cells), back to where it started
      await page.evaluate(() => { hexmap.cpu.length = 0; });
      for (let i = 0; i < 40; i++) await page.evaluate(i => new Promise(r => { hexmap.setView(hexmap.cam.cx, hexmap.cam.cy, Math.log2(hexmap.cam.k) + (i < 20 ? 1 : -1) * Math.log2(1.015)); requestAnimationFrame(() => r()); }), i);
      ms.zoom = await page.evaluate(() => { const v = hexmap.cpu.slice().sort((a, b) => a - b); return { med: +v[v.length >> 1]?.toFixed(2), p95: +v[Math.floor(v.length * 0.95)]?.toFixed(2), max: +v[v.length - 1]?.toFixed(2) }; });
      await page.waitForTimeout(200);
      const file = `${OUT}/${map}-${mode}-w${w}${A.tag ? '-' + A.tag : ''}.png`;
      await page.screenshot({ path: file });
      console.log(JSON.stringify({ file, map, mode, w, ms, info: await page.evaluate(() => ({ names: hexmap.namesShown, pills: hexmap.pillsShown, cells: hexmap.cellTextShown, districts: hexmap.districtsShown })), errors: errors.splice(0) }));
    }
  }
  await ctx.close();
}
await browser.close();
