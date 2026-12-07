// Open the built hexagon map (<site>/hexmap/) in headless Chromium and check it against the live R2 release: every zoom
// rung is reached, a book opens with pictures, a picture's information shows, the toggle switches bundles at the same view.
//   node deploy/check-hexmap.mjs            the page from the build folder (DIST) at the GitHub Pages address, data from R2
//   node deploy/check-hexmap.mjs --site     the page from the live site (after publish-pages.sh --push)
// Then every map of the config, listed or hidden, by its direct link (#map=<id>&bundle=<b>, every bundle of its toggle), in
// dark and light: it opens, names are drawn (none a placeholder), credits carry a licence and a link, the chooser lists
// exactly the listed maps plus the open one if it is hidden; picture maps load atlas sheets near in and a book's pictures;
// "Colour by" on bl1m, "Light the additions" on MONET and FineWeb 2.17B, a clip plays on the audio map.
//   EXPECT_LISTED=bl1m,monet104,...       the chooser must list exactly these, in this order (else: the config's maps without hidden)
// Also: a first visit on a light-scheme system opens dark; on a timeline map (OpenAlex Live) the time bar steps and plays,
// counts are as of the month, Color by month, What arrived, and a header search for a real query flies to a located cell;
// on MONET + 8 one added collection alone lights exactly the cells the baked counts give it, and the book agrees.
// Each mode is chosen by storing it (the page opens dark unless a visitor chose otherwise).
// Env: DIST (built site, default /data2/hunt-lab/pages-dist), OUT (screenshots), PLAYWRIGHT (folder with
// node_modules/playwright-core; tools/playwright.cjs). Prints one line per check; exits 1 on a failed check, request or page error
// (requests to the analytics hosts googletagmanager.com and google-analytics.com are not counted; the number ignored is printed).
import { existsSync, mkdirSync } from 'node:fs';
import pw from '../tools/playwright.cjs';      // PLAYWRIGHT=<folder holding node_modules/playwright-core>
const DIST = process.env.DIST || '/data2/hunt-lab/pages-dist', OUT = process.env.OUT || '/data2/hunt-lab/deploy/check', site = process.argv.includes('--site');
const SITE = 'https://enjalot.github.io/latent-space/';
const TYPES = { html: 'text/html', js: 'text/javascript', css: 'text/css', json: 'application/json', webp: 'image/webp', png: 'image/png', svg: 'image/svg+xml' };
mkdirSync(OUT, { recursive: true });
// GPU=1: the machine's GPU (Vulkan ANGLE, as test/gesture.mjs) instead of software GL, which needs minutes per frame on OpenAlex Live (every cell drawn)
const GL = process.env.GPU === '1' ? ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] : pw.SOFTWARE_GL;
const browser = await pw.launch({ args: [...GL, '--autoplay-policy=no-user-gesture-required'] });      // a clip may play without a click
const errors = [], failed = [], hosts = {}; let requests = 0; let monetThumbs = 0, release = 0, atlas = 0, presence = 0;
const ANALYTICS = /(^|\.)(googletagmanager|google-analytics)\.com$/; let ignored = 0;      // page analytics: not data, never counted
const skip = u => ANALYTICS.test(new URL(u).host) && ++ignored;
// a picture with no stored thumbnail is loaded from its source site, falling through the record's URLs (book.js, main.js
// fillExt): a source that no longer serves the image is the page's handled case, counted and printed, not a failure.
// Anything from our hosts (the site, the R2 bucket) or the search APIs still fails the check.
const OURS = /(^|\.)(github\.io|latent\.download|sciencemadereadable\.com|openalex\.org)$/, sourceImages = [];
const source = (u, type) => type === 'image' && !OURS.test(new URL(u).host) && sourceImages.push(u);
/** a page in a new context (colour scheme), its errors and failed requests counted, the build served for SITE unless --site */
async function newPage(colorScheme = 'dark', stored = colorScheme) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme });
  if (stored) await ctx.addInitScript(m => { try { localStorage.setItem('hexmap.appearance', m); } catch {} }, stored);      // the visitor's choice
  const p = await ctx.newPage();
  p.on('pageerror', e => errors.push(String(e.message).slice(0, 200)));
  p.on('response', r => { requests++; const u = new URL(r.url()); hosts[u.host] = (hosts[u.host] || 0) + 1; if (u.pathname.startsWith('/monet/thumbs/full-128-20260908a/')) monetThumbs++; if (u.pathname.startsWith('/hunt/')) release++; if (/\/atlas\//.test(u.pathname) && r.status() < 400) atlas++; if (/-presence\//.test(u.pathname) && r.status() < 400) presence++; if (r.status() >= 400 && !skip(r.url()) && !source(r.url(), r.request().resourceType())) failed.push(`${r.status()} ${r.url()}`); });      // any 4xx/5xx fails: the page asks only for files the bundle lists
  p.on('requestfailed', r => { const t = r.failure()?.errorText || ''; if (!/ABORTED/.test(t) && r.method() !== 'HEAD' && !skip(r.url()) && !source(r.url(), r.resourceType())) failed.push(`${t} ${r.url()}`); });
  if (!site) await p.route(SITE + '**', route => {
    const q = new URL(route.request().url()).pathname.replace('/latent-space/', '').replace(/\/$/, '/index.html') || 'index.html', f = `${DIST}/${q}`;
    return existsSync(f) ? route.fulfill({ path: f, contentType: TYPES[q.split('.').pop()] || 'application/octet-stream' }) : route.fulfill({ status: 404, body: 'not found' });
  });
  return p;
}
let page = await newPage();
let bad = 0; const check = (ok, what) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`); if (!ok) bad++; };
const idle = () => page.waitForFunction('window.hexmap && hexmap.idle()', null, { timeout: 120000 });
const shot = name => page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${name}.png`, timeout: 120000 }).catch(() => {});
try {
  await page.goto(SITE + 'hexmap/', { waitUntil: 'load' });
  await page.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 120000 }); await idle(); await shot('whole');
  const first = await page.evaluate(() => hexmap.bundle); check(!!first, `opens ${first}`);
  const rungs = await page.evaluate(() => [...document.querySelectorAll('#ladder .rung')].map(b => b.textContent.trim()));
  check(rungs.length >= 4, `zoom ladder: ${rungs.join(', ')}`);
  for (let i = 0; i < rungs.length; i++) {
    await page.evaluate(i => document.querySelectorAll('#ladder .rung')[i].click(), i); await page.waitForTimeout(1200); await idle();
    const here = await page.evaluate(() => [...document.querySelectorAll('#ladder .rung')].findIndex(b => b.classList.contains('here')));
    check(here === i || (i === rungs.length - 1 && here >= i - 1), `rung ${i} (${rungs[i]}) reached`); await shot(`rung${i}`);
  }
  // open water at several zooms: the corners just outside the land, from the whole map down to cell size
  for (const w of [0.5, 3, 12, 40]) for (const [fx, fy] of [[-0.15, -0.15], [1.15, -0.1], [-0.1, 1.15], [1.1, 1.1], [0.5, -0.2]]) {
    await page.evaluate(([w, fx, fy]) => { const L = hexmap.B.fits.land; hexmap.setHexW(w, L[0] + fx * (L[2] - L[0]), L[1] + fy * (L[3] - L[1])); }, [w, fx, fy]);
    await page.waitForTimeout(300); await idle();
  }
  check(true, 'panned over open water at 4 zooms, 5 places each');
  await page.evaluate(() => hexmap.flyTo(hexmap.fitBox(hexmap.B.fits.land, 1.04))); await page.waitForTimeout(1500); await idle();
  await page.evaluate(() => hexmap.setHexW(40)); await idle();
  const cell = await page.evaluate(() => { for (const b of hexmap.G.ready()) return b.orig[0]; return -1; });
  check(cell >= 0, 'cells loaded');
  await page.evaluate(c => hexmap.openBook(c), cell);
  await page.waitForFunction(() => document.querySelectorAll('#book .card img, #book .card').length > 0, null, { timeout: 60000 }).catch(() => {});
  await page.waitForTimeout(4000); await shot('book');
  check(await page.evaluate(() => document.querySelectorAll('#book .card').length) > 0, 'book opens with pictures');
  await page.evaluate(() => document.querySelector('#book .card').click());
  await page.waitForFunction(() => hexmap.infoShown?.shown?.length > 0, null, { timeout: 60000 }).catch(() => {});
  const info = await page.evaluate(() => hexmap.infoShown); await shot('picture');
  check(!!info?.shown?.length, `picture information: ${info?.shown?.join(', ') || 'none'}`);
  await page.evaluate(() => { document.querySelector('#book .viewer .v-x')?.click(); document.querySelector('#book .b-x')?.click(); });
  const before = await page.evaluate(() => ({ ...hexmap.cam }));
  const other = await page.evaluate(b => [...document.querySelectorAll('#version button')].findIndex(x => !x.classList.contains('on')), first);
  await page.evaluate(i => document.querySelectorAll('#version button')[i].click(), other);
  await page.waitForFunction(f => hexmap.bundle !== f, first, { timeout: 60000 }).catch(() => {}); await page.waitForTimeout(1500);
  const after = await page.evaluate(() => ({ b: hexmap.bundle, ...hexmap.cam }));
  check(after.b !== first && Math.abs(after.cx - before.cx) < 1e-6 && Math.abs(after.k - before.k) < 1e-9, `toggle opens ${after.b} at the same view`);
  check(release > 0, `bundle and stores read from the R2 release (${release} requests)`);
  // every map of the chooser opens at its whole-map fit, and says so in the hash
  const maps = await page.evaluate(() => hexmap.maps.map(m => m.id));
  for (const id of maps.slice(1).concat(maps[0])) {
    await page.evaluate(id => hexmap.switchMap(id), id); await page.waitForTimeout(1500); await idle(); await shot(`map-${id}`);
    const st = await page.evaluate(() => ({ b: hexmap.bundle, k: hexmap.cam.k, hash: location.hash, toggle: !document.getElementById('g-version').hidden, adds: !document.getElementById('g-show').hidden }));
    check(st.hash.includes(`map=${id}`), `map ${id} opens ${st.b} (toggle ${st.toggle ? 'shown' : 'hidden'}, additions controls ${st.adds ? 'shown' : 'hidden'})`);
    for (const w of [0.5, 12]) { await page.evaluate(w => { const L = hexmap.B.fits.land; hexmap.setHexW(w, L[0] - 0.1 * (L[2] - L[0]), L[1] - 0.1 * (L[3] - L[1])); }, w); await page.waitForTimeout(300); await idle(); }
  }
} catch (e) { check(false, 'unexpected: ' + e.message.split('\n')[0]); }
// every map by its direct link, in both modes
// monet104-plus8: its names_note counts 2 placeholders, but 3 more "Region N" names came with the names carried over from
// monet104-base (live, byte-identical, since hexmap-20261130a). KNOWN_PLACEHOLDERS=<bundle>=<n>,... replaces this.
const KNOWN_PH = Object.fromEntries((process.env.KNOWN_PLACEHOLDERS ?? 'monet104-plus8=3').split(',').filter(Boolean).map(x => x.split('=')).map(([k, v]) => [k, +v]));
const ready = p => p.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 180000 }).then(() => p.waitForFunction('hexmap.idle()', null, { timeout: 180000 })).catch(async e => {      // say what is still pending
  const w = await p.evaluate(() => JSON.stringify({ b: hexmap.bundle, N: hexmap.N?.pending(), FAR: hexmap.FAR?.pending(), G: hexmap.G?.pending(), TXT: hexmap.TXT?.pending?.(), DS: hexmap.DS?.pending(), SETS: hexmap.SETS?.pending(), PV: hexmap.PV?.pending?.(), want: hexmap.lastWant, set: hexmap.SETS?.key })).catch(() => '?');
  throw new Error(`not idle after 180 s: ${w}`); });
const cards = p => p.evaluate(() => [...document.querySelectorAll('.pk-card')].map(b => b.dataset.id));
const toBiggest = (p, w) => p.evaluate(w => { const c = hexmap.B.clusters.slice().sort((a, b) => b.n_cells - a.n_cells)[0]; hexmap.setHexW(w, (c.box[0] + c.box[2]) / 2, (c.box[1] + c.box[3]) / 2); }, w);
try {
  const MAPS = await page.evaluate(() => hexmap.maps.map(m => ({ id: m.id, hidden: !!m.hidden, bundles: [...new Set([m.bundle, ...(m.toggle || []).map(t => t.bundle)])] })));
  const listed = process.env.EXPECT_LISTED ? process.env.EXPECT_LISTED.split(',') : MAPS.filter(m => !m.hidden).map(m => m.id);
  const same = (a, b) => a.length === b.length && a.every(x => b.includes(x));
  check(MAPS.filter(m => !m.hidden).map(m => m.id).join() === listed.join(), `the config lists ${MAPS.filter(m => !m.hidden).map(m => m.id).join(', ')} in this order (expected ${listed.join(', ')}); hidden: ${MAPS.filter(m => m.hidden).map(m => m.id).join(', ') || 'none'}`);
  {      // a first visit (nothing stored) on a light-scheme system: dark before the first paint, and after
    const lp = await newPage('light', null);
    await lp.goto(SITE + 'hexmap/', { waitUntil: 'commit' });
    const first = await lp.waitForFunction(() => document.documentElement.dataset.mode, null, { timeout: 60000 }).then(h => h.jsonValue());
    await ready(lp); const after = await lp.evaluate(() => ({ html: document.documentElement.dataset.mode, theme: hexmap.theme.mode, pref: hexmap.appearance.pref, meta: document.querySelector('meta[name="theme-color"]')?.content }));
    check(first === 'dark' && after.html === 'dark' && after.theme === 'dark' && after.pref === 'dark', `opens dark on a light-scheme system (first paint ${first}; ${JSON.stringify(after)})`);
    await lp.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-first-visit-light-system.png`, timeout: 120000 }).catch(() => {});
    await lp.context().close();
  }
  for (const scheme of ['dark', 'light']) {
    await page.close().catch(() => {}); page = await newPage(scheme);
    for (const m of MAPS) for (const b of m.bundles) {
      const tag = `${scheme} ${m.id}/${b}`, a0 = atlas;
      await page.goto('about:blank'); await page.goto(SITE + `hexmap/#map=${m.id}&bundle=${b}`, { waitUntil: 'load' }); await ready(page); await page.waitForTimeout(1500);      // a fresh load, as a shared link opens
      const st = await page.evaluate(() => ({ b: hexmap.bundle, mode: document.documentElement.dataset.mode, hash: location.hash, names: hexmap.namesShown || 0, kind: hexmap.B.text ? (hexmap.AUD ? 'audio' : 'text') : 'pictures',
        ph: [...hexmap.B.clusters, ...(hexmap.B.families || [])].filter(c => /^(region|cluster|district|family) \d+$/i.test(c.name || '')).length,
        credits: document.getElementById('credits')?.innerText || '', links: [...document.querySelectorAll('#credits a[href^="http"]')].length, sets: hexmap.SETS?.available().length || 0 }));
      for (const w of [3, 6, 12]) { await toBiggest(page, w); await page.waitForTimeout(800); await ready(page); st.names = Math.max(st.names, await page.evaluate(() => hexmap.namesShown || 0)); }      // names fade in with zoom: the most seen at the whole map or 3, 6, 12 px in the biggest region
      st.declared = +((await page.evaluate(() => hexmap.B.manifest.names_note || '')).match(/(\d+) placeholders?/)?.[1] || 0) + (KNOWN_PH[b] || 0);      // placeholders the manifest owns up to, plus known ones
      const cs = await cards(page), want = MAPS.filter(x => !x.hidden || x.id === m.id).map(x => x.id);      // in the config's order
      check(st.b === b && st.mode === scheme && st.hash.includes(`map=${m.id}`), `${tag}: opens by its link (${st.kind}, ${scheme} mode)`);
      check(st.names > 0 && st.ph <= st.declared, `${tag}: ${st.names} names drawn (whole map or 3-12 px), ${st.ph} placeholder names (${st.declared} declared in names_note)`);
      check(/Licen[cs]e/.test(st.credits) && st.links > 0, `${tag}: credits carry a license and ${st.links} source link(s)`);
      check(cs.join() === want.join(), `${tag}: the chooser lists ${cs.join(', ')}${m.hidden ? ' (hidden: listed only while open)' : ''}`);
      await toBiggest(page, 40); await page.waitForTimeout(800); await ready(page); await page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${scheme}-${b}.png`, timeout: 120000 }).catch(() => {});
      if (st.kind === 'pictures') {
        check(atlas > a0, `${tag}: atlas sheets near in (${atlas - a0} loaded)`);
        if (scheme === 'dark') {
          const cell = await page.evaluate(() => { let best = -1, n = 0; for (const blk of hexmap.G.ready()) for (let i = 0; i < blk.n; i++) if (blk.count[i] > n) { n = blk.count[i]; best = blk.orig[i]; } return best; });
          await page.evaluate(c => hexmap.openBook(c), cell);
          await page.waitForFunction(() => [...document.querySelectorAll('#book .card img')].filter(i => i.complete && i.naturalWidth > 0).length >= 3, null, { timeout: 60000 }).catch(() => {});
          const pics = await page.evaluate(() => { const im = [...document.querySelectorAll('#book .card img')]; return { ok: im.filter(i => i.complete && i.naturalWidth > 0).length, n: document.querySelectorAll('#book .card').length }; });
          check(pics.ok >= 3, `${tag}: a book's pictures load from the store (${pics.ok} of ${pics.n} cards shown)`);
          await page.evaluate(() => document.querySelector('#book .b-x')?.click());
        }
      }
      if (st.kind === 'audio' && scheme === 'dark') {
        const r = await page.evaluate(async () => { let c = -1; for (const blk of hexmap.G.ready()) { for (let i = 0; i < blk.n && c < 0; i++) if (hexmap.AUD.hasWaveform(blk.orig[i])) c = blk.orig[i]; if (c >= 0) break; }
          if (c < 0) return { c }; const ok = await hexmap.AUD.playCell(c, '', { maxDur: 3 }); return { c, ok, st: hexmap.AUD.getState() }; });
        check(r.c >= 0 && r.ok && r.st?.playing, `${tag}: a clip plays (cell ${r.c}, ${r.st?.duration?.toFixed?.(1)} s${r.st?.error ? ', ' + r.st.error : ''})`);
        await page.evaluate(() => hexmap.AUD.stop());
      }
      if (m.id === 'bl1m' && st.sets) {
        const key = await page.evaluate(() => hexmap.SETS.available()[0].key);
        await page.evaluate(k => document.querySelector(`.col-btn[data-key="${k}"]`).click(), key);
        await page.waitForFunction(k => hexmap.SETS.key === k && hexmap.SETS.ix, key, { timeout: 60000 }).catch(() => {}); await ready(page);
        const rows = await page.evaluate(() => ({ rows: document.querySelectorAll('#set-legend .sl-row').length, segs: hexmap.G.visible.reduce((a, b) => a + (hexmap.SETS.lines(b)?.n || 0), 0) }));
        check(rows.rows > 0 && rows.segs > 0, `${tag}: Colour by ${key}: ${rows.rows} legend rows, ${rows.segs} outline segments near in`);
        await page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${scheme}-${b}-colourby.png`, timeout: 120000 }).catch(() => {});
      }
      if (scheme === 'dark' && await page.evaluate(() => !hexmap.TL && !!hexmap.B.manifest.design?.presence)) {      // presence-1 far out: an isolated group of a set lights from its presence tiles
        const key = await page.evaluate(() => Object.keys(hexmap.B.manifest.design.presence.sets || {}).find(k => hexmap.SETS.available().some(s => s.key === k)));
        if (key) {
          const p0 = presence;
          await page.evaluate(() => hexmap.flyTo(hexmap.fitBox(hexmap.B.fits.land, 1.04))); await page.waitForTimeout(1200); await ready(page);
          await page.evaluate(k => { if (hexmap.SETS.key !== k) document.querySelector(`.col-btn[data-key="${k}"]`).click(); }, key); await page.waitForFunction(k => hexmap.SETS.key === k && hexmap.SETS.ix, key, { timeout: 60000 }).catch(() => {});      // an earlier step may have left it on
          await page.evaluate(() => { hexmap.SETS.hover = [0]; hexmap.SETS.setIso(); }); await page.waitForTimeout(800); await ready(page);
          const pr = await page.evaluate(() => hexmap.presence);
          check(pr?.iso && pr.farOn && presence > p0, `${tag}: far out, ${key} group 0 isolated lights from its presence tiles (${presence - p0} loaded)`);
          await page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${scheme}-${b}-presence.png`, timeout: 120000 }).catch(() => {});
          await page.evaluate(k => { hexmap.SETS.hover = null; hexmap.SETS.setIso(); if (hexmap.SETS.key === k) document.querySelector(`.col-btn[data-key="${k}"]`).click(); }, key);
        }
      }
      if (scheme === 'dark' && await page.evaluate(() => !!hexmap.TL)) {      // a map that grows by month (OpenAlex Live)
        await page.evaluate(() => hexmap.flyTo(hexmap.fitBox(hexmap.B.fits.land, 1.04))); await page.waitForTimeout(1200); await ready(page);
        const t0 = await page.evaluate(() => ({ steps: document.querySelectorAll('#timebar .tb-step').length, m: hexmap.TL.m, last: hexmap.TL.last }));
        const tot = await page.evaluate(() => { const T = hexmap.TL, out = []; for (let m = 0; m <= T.last; m++) { T.go(m, false); out.push(T.total()); } return out; });
        check(t0.steps === t0.last + 1 && t0.m === t0.last && tot.every((v, i) => !i || v >= tot[i - 1]) && tot[tot.length - 1] > tot[0] && tot[tot.length - 1] === await page.evaluate(() => hexmap.B.manifest.n_rows),
          `${tag}: the time bar has ${t0.steps} months, opens on the latest, steps with totals rising to n_rows (${tot.map(v => (v / 1e6).toFixed(2) + 'M').join(', ')})`);
        const asOf = await page.evaluate(async () => { const T = hexmap.TL; await new Promise(r => { const t = () => (T.index ? r() : setTimeout(t, 100)); t(); });
          const c = hexmap.B.clusters.find(c => T.clusterBorn(c) >= 1) || hexmap.B.clusters[0]; hexmap.setHexW(20, (c.box[0] + c.box[2]) / 2, (c.box[1] + c.box[3]) / 2); T.go(T.last, false);
          await new Promise(r => { const t = () => (hexmap.idle() ? r() : setTimeout(t, 100)); setTimeout(t, 300); });
          for (const b of hexmap.G.visible) for (let i = 0; i < b.n; i++) { const cell = b.orig[i], mo = hexmap.cellMonths(cell); if (!mo) continue; const k = mo.findIndex((v, j) => j > 0 && v > 0); if (k < 1) continue;
            const late = hexmap.asOfCount(cell); T.go(k - 1, false); const early = hexmap.asOfCount(cell); T.go(T.last, false); if (early < late) return { cell, k, early, late }; }
          return null; });
        check(!!asOf, `${tag}: counts are as of the month (cell ${asOf?.cell}: ${asOf?.early} works before month ${asOf?.k}, ${asOf?.late} at the latest)`);
        await page.evaluate(() => { hexmap.TL.go(hexmap.TL.last - 2, false); hexmap.TL.play(); });
        const playing = await page.evaluate(() => hexmap.TL.playing);
        await page.waitForFunction(() => !hexmap.TL.playing, null, { timeout: 20000 }).catch(() => {});
        const end = await page.evaluate(() => ({ m: hexmap.TL.m, last: hexmap.TL.last, playing: hexmap.TL.playing }));
        check(playing && end.m === end.last && !end.playing, `${tag}: play runs to the last month and stops (${end.m} of ${end.last})`);
        await page.evaluate(() => document.querySelector('#timebar .tb-col').click()); await page.waitForTimeout(800); await ready(page);
        const col = await page.evaluate(() => ({ on: hexmap.SETS?.key === hexmap.TL.set?.key && !!hexmap.SETS?.key, pressed: document.querySelector('#timebar .tb-col').getAttribute('aria-pressed'), coloured: [...document.querySelectorAll('#timebar .tb-step i')].filter(i => i.style.background).length }));
        check(col.on && col.pressed === 'true' && col.coloured > 0, `${tag}: Color by month colours the map and the steps (${col.coloured} coloured steps)`);
        await page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${scheme}-${b}-bymonth.png`, timeout: 120000 }).catch(() => {});
        await page.evaluate(() => document.querySelector('#timebar .tb-col').click());
        await page.evaluate(() => document.querySelector('#timebar .tb-what').click()); await page.waitForTimeout(800);
        const what = await page.evaluate(() => { const el = document.querySelector('#timebar .tb-whatpanel'); return { shown: !el.hidden, head: el.querySelector('.tw-h')?.textContent, rows: el.querySelectorAll('.tw-row').length }; });
        check(what.shown && what.rows > 0, `${tag}: What arrived: "${what.head}", ${what.rows} places`);
        await page.evaluate(() => document.querySelector('#timebar .tb-what').click());
        const q = process.env.SEARCH_QUERY || 'protein structure prediction with deep learning';
        const sr = await page.evaluate(async q => { const S = hexmap.search; if (!S?.enabled) return { enabled: false }; await S.run(q);
          for (let i = 0; i < 100 && !hexmap.search.nResults; i++) await new Promise(r => setTimeout(r, 200));
          const items = hexmap.search.items(), i = items.findIndex(x => x.loc); if (i < 0) return { enabled: true, n: items.length, located: 0 };
          hexmap.search.select(i); await new Promise(r => setTimeout(r, 2500)); const L = items[i].loc, k = hexmap.cam.k;
          return { enabled: true, n: items.length, located: items.filter(x => x.loc).length, title: items[i].title, cell: L.cell, off: Math.hypot(hexmap.cam.cx - L.x, hexmap.cam.cy - L.y) * k, w: k * Math.sqrt(3) }; }, q);
        check(sr.enabled && sr.located > 0 && sr.off < 200, `${tag}: header search "${q}": ${sr.n} results, ${sr.located} located; the first located ("${(sr.title || '').slice(0, 60)}") flies to cell ${sr.cell} (centre ${sr.off?.toFixed?.(0)} px away, hexagon ${sr.w?.toFixed?.(0)} px)`);
        await page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${scheme}-${b}-search.png`, timeout: 120000 }).catch(() => {});
        await page.evaluate(() => hexmap.search.clear());
        if (await page.evaluate(() => !!document.querySelector('.col-btn[data-key="year"]'))) {      // the Year legend: hover isolates a group, a click pins it, a second click lets go (9efcc44)
          await page.evaluate(() => document.querySelector('.col-btn[data-key="year"]').click());
          await page.waitForFunction(() => hexmap.SETS?.key === 'year' && document.querySelectorAll('#set-legend .sl-row').length > 2, null, { timeout: 60000 }).catch(() => {}); await ready(page);
          const row = async g => { await page.evaluate(g => document.querySelector(`#set-legend .sl-row[data-g="${g}"]`).scrollIntoView({ block: 'center' }), g); return (await page.$(`#set-legend .sl-row[data-g="${g}"]`)).boundingBox(); };
          const state = () => page.evaluate(() => ({ iso: hexmap.SETS.iso ? [...hexmap.SETS.iso] : null, lock: [...hexmap.SETS.lock], out: document.querySelectorAll('#set-legend .sl-row.out').length, locked: [...document.querySelectorAll('#set-legend .sl-row.locked')].map(r => +r.dataset.g), n: document.querySelectorAll('#set-legend .sl-row').length }));
          const g = 2, bb = await row(g); await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2); await page.waitForTimeout(400);
          const hov = await state();
          await page.mouse.down(); await page.mouse.up(); await page.waitForTimeout(300); await page.mouse.move(5, 400); await page.waitForTimeout(400);
          const pin = await state();
          const bb2 = await row(g); await page.mouse.move(bb2.x + bb2.width / 2, bb2.y + bb2.height / 2); await page.mouse.down(); await page.mouse.up(); await page.waitForTimeout(300); await page.mouse.move(5, 400); await page.waitForTimeout(400);
          const off = await state();
          check(hov.iso?.join() === String(g) && hov.out === hov.n - 1 && pin.lock.join() === String(g) && pin.locked.join() === String(g) && pin.iso?.join() === String(g) && !off.lock.length && !off.locked.length && !off.iso,
            `${tag}: Year legend: hovering row ${g} isolates it (${hov.out} of ${hov.n} rows dimmed), a click pins it (still pinned after the pointer leaves), a second click lets go (${JSON.stringify({ hov: hov.iso, pin: pin.lock, off: off.lock })})`);
          await page.evaluate(() => document.querySelector('.col-btn[data-key="year"]').click());
        }
      }
      if (scheme === 'dark' && b === 'monet104-plus8') {      // one added collection alone (the owner's case: Prelinger)
        const man = await page.evaluate(() => hexmap.B.manifest), added = man.collections.filter(c => c.kind !== 'base'), c0 = added.find(c => c.key === 'prelinger') || added[0];
        await page.goto('about:blank'); await page.goto(SITE + `hexmap/#map=${m.id}&bundle=${b}&show=1&off=${added.filter(c => c.key !== c0.key).map(c => c.key).join(',')}`, { waitUntil: 'load' }); await ready(page);
        const r = await page.evaluate(async key => {
          const base = hexmap.B.base, set = hexmap.B.manifest.design.sets.find(x => x.key === 'collection'), G1 = set.groups.length + 1;
          const ix = (await (await fetch(base + 'baked/design/sets.json')).json()).sets.collection, raw = await (await fetch(base + set.files.table)).arrayBuffer();
          const tab = set.dtype === '<u4' ? new Uint32Array(raw) : new Uint16Array(raw), c0 = hexmap.B.manifest.collections.find(c => c.key === key), g = ix.columns[c0.id];
          const f = hexmap.B.find[key][0]; hexmap.setView(f[2], f[3], Math.log2(30 / Math.sqrt(3)));
          await new Promise(r => { const t = () => (hexmap.idle() ? r() : setTimeout(t, 150)); setTimeout(t, 400); });
          const out = []; for (const b of hexmap.G.visible) for (let i = 0; i < b.n; i += 3) { const c = b.orig[i], s = hexmap.selCount(c); if (s) out.push([c, s[0], tab[c * G1 + g]]); }
          return { out, name: c0.name }; }, c0.key);
        const wrong = r.out.filter(([c, k, want]) => k !== want), lit = r.out.filter(x => x[1] > 0);
        check(r.out.length > 200 && lit.length > 0 && !wrong.length, `${tag}: ${r.name} alone: ${lit.length} of ${r.out.length} sampled cells lit, each exactly where the baked counts hold it${wrong.length ? ` (disagree: ${JSON.stringify(wrong.slice(0, 3))})` : ''}`);
        if (lit.length) {
          const [cell, , want] = lit[0]; await page.evaluate(c => hexmap.openBook(c), cell);
          await page.waitForFunction(() => hexmap.bookSel, null, { timeout: 60000 }).catch(() => {});
          const bs = await page.evaluate(() => ({ ...hexmap.bookSel, text: document.querySelector('#book .b-adds-t')?.textContent }));
          check(bs.n === want && (bs.by?.[c0.key] || 0) === bs.n && Object.keys(bs.by || {}).length === 1, `${tag}: ${r.name} alone: the book header says "${bs.text}" (baked: ${want})`);
          await page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${scheme}-${b}-alone.png`, timeout: 120000 }).catch(() => {});
          await page.evaluate(() => document.querySelector('#book .b-x')?.click());
        }
        await page.goto('about:blank'); await page.goto(SITE + `hexmap/#map=${m.id}&bundle=${b}`, { waitUntil: 'load' }); await ready(page);      // back to the link as it was, for the checks that follow
      }
      if (b === 'monet104-plus8' || b === 'fineweb2b-plus-openalex') {
        await page.evaluate(() => hexmap.setHexW(3)); const shown = await page.evaluate(() => !document.getElementById('g-show').hidden);
        await page.evaluate(() => document.querySelectorAll('#show button')[1]?.click()); await page.waitForTimeout(800); await ready(page);
        check(shown && await page.evaluate(() => hexmap.state.mode) === 1, `${tag}: Light the additions is offered and lights them`);
        await page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${scheme}-${b}-additions.png`, timeout: 120000 }).catch(() => {});
        await page.evaluate(() => document.querySelectorAll('#show button')[0]?.click());
      }
    }
  }
} catch (e) { check(false, 'every map by link: ' + e.message.split('\n')[0]); }
check(monetThumbs > 0, `MONET thumbnails read through the rewrite from the existing store (${monetThumbs} requests)`);
check(errors.length === 0, `no page errors${errors.length ? ': ' + errors.slice(0, 3).join(' | ') : ''}`);
check(failed.length === 0, `no failed requests${failed.length ? ': ' + failed.slice(0, 4).join(' | ') : ''}`);
if (ignored) console.log(`note analytics requests failing, not counted: ${ignored}`);
if (sourceImages.length) console.log(`note source-site images unavailable (the page falls back), not counted: ${sourceImages.length}: ${[...new Set(sourceImages.map(u => new URL(u).host))].join(', ')}`);
console.log(JSON.stringify({ requests, failed: failed.length, analytics_failures_ignored: ignored, hosts }));
await browser.close(); process.exit(bad ? 1 : 0);
