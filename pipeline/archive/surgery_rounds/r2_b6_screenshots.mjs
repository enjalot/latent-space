/**
 * Round 2 — B6 automated Playwright screenshots for the updated hunt world:
 *   http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r2-viewer/#world=surgery-r2-bl-e3dbal-flat
 * Captures desktop (1440x900) and phone (390x844) views at:
 *   - Landing overview
 *   - New British Library rooms (1805, 1812) + inside 1805
 *   - Three untouched MONET rooms (0, 100, 500)
 * Verifies 0 fatal page errors and reports HTTP 4xx/5xx failures.
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require('/home/enjalot/code/trajectory-lab-mobile-pr/node_modules/playwright');

const WORLD = process.argv[2] || 'surgery-r2-bl-e3dbal-flat';
const URL = `http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r2-viewer/#world=${WORLD}`;
const OUT_DIR = process.argv[3] || '/data2/hunt-lab/cluster/surgery-view/shots';
const MODE = process.argv[4] || 'both';
fs.mkdirSync(OUT_DIR, { recursive: true });

async function waitFrames(page, n = 4, extraMs = 1500) {
  await page.evaluate(
    (frames) => new Promise((res) => {
      let k = 0;
      const tick = () => (++k >= frames ? res() : requestAnimationFrame(tick));
      requestAnimationFrame(tick);
    }),
    n,
  );
  if (extraMs > 0) await page.waitForTimeout(extraMs);
}

async function runViewport(browser, tag, viewport) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const pageErrors = [];
  const badResponses = [];
  page.on('pageerror', (e) => pageErrors.push(String(e)));
  page.on('response', (r) => {
    if (r.status() >= 400 && !r.url().includes('favicon')) {
      badResponses.push(`${r.status()} ${r.url()}`);
    }
  });

  await page.goto(URL, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForFunction(
    () => window.proto && window.proto.top && window.proto.top.items && window.proto.top.items.length > 1805
      && document.getElementById('loading')?.classList.contains('gone'),
    null,
    { timeout: 60000 },
  );
  await page.evaluate(() => {
    window.proto.knobs.setOpen(false);
    document.getElementById('knobs')?.classList.remove('open');
  });
  await waitFrames(page, 2, 1500);

  const info = await page.evaluate(() => ({
    world: window.proto.world.name,
    nClusters: window.proto.world.clusters.length,
    topItems: window.proto.top.items.length,
    spacingMode: window.proto.top.spacing?.mode || null,
    sampleNew: window.proto.world.clusters.slice(1805, 1810).map((c) => ({ id: c.id, label: c.label, count: c.count })),
  }));

  const shots = [];
  async function snap(name) {
    const fp = path.join(OUT_DIR, `r2-b6-${tag}-${name}.png`);
    await page.evaluate(() => { window.proto.stage.stop(); window.proto.stage.renderOnce(); });
    await page.screenshot({ path: fp, timeout: 60000 });
    await page.evaluate(() => { window.proto.stage.start(); });
    shots.push(fp);
    console.log(`saved ${fp}`);
  }

  async function approachClear(cid, radii = 2.6) {
    await page.evaluate(({ id, r }) => {
      const items = window.proto.top.items;
      const g = window.proto.top.indexOf(id);
      const it = items[g];
      const c = it.position;
      const dirs = [
        [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1],
        [0.6, 0.5, 0.6], [-0.6, 0.5, 0.6], [0.6, -0.5, 0.6], [-0.6, -0.5, 0.6],
        [0.6, 0.5, -0.6], [-0.6, 0.5, -0.6], [0.4, 0.3, 1.0], [-0.4, 0.3, -1.0],
      ];
      let bestDir = dirs[0], bestClear = -1e9;
      for (const d of dirs) {
        const len = Math.hypot(d[0], d[1], d[2]);
        const ux = d[0] / len, uy = d[1] / len, uz = d[2] / len;
        const dist = it.reach * r;
        const px = c[0] + ux * dist, py = c[1] + uy * dist, pz = c[2] + uz * dist;
        let minClear = 1e9;
        for (let j = 0; j < items.length; j++) {
          if (j === g) continue;
          const o = items[j];
          const gap = Math.hypot(px - o.position[0], py - o.position[1], pz - o.position[2]) - (o.bound ?? o.reach);
          if (gap < minClear) minClear = gap;
        }
        if (minClear > bestClear) { bestClear = minClear; bestDir = d; }
      }
      window.proto.approach(id, r, bestDir);
    }, { id: cid, r: radii });
  }

  // 1. Overview
  await snap('overview');

  // 2. New British Library rooms (approach from clearest direction so KTX2 near tile & shrink-wrap shell load!)
  for (const cid of [1805, 1812]) {
    await approachClear(cid, 2.7);
    await waitFrames(page, 2, 1800);
    await snap(`new-bl-${cid}`);
  }

  // 3. Three untouched MONET rooms (0, 100, 500)
  for (const cid of [0, 100, 500]) {
    await approachClear(cid, 2.7);
    await waitFrames(page, 2, 1600);
    await snap(`untouched-monet-${cid}`);
  }

  // 4. Enter new BL room 1805 (desktop only) to verify interior atlas + BL range thumb fetch (HTTP 206!)
  let interiorCheck = null;
  if (tag === 'desktop') {
    await approachClear(1805, 2.5);
    await waitFrames(page, 2, 1000);
    await page.evaluate(() => window.proto.enterCluster(1805));
    await waitFrames(page, 4, 2500);
    await snap('inside-bl-1805');
    interiorCheck = await page.evaluate(() => ({
      inCluster: window.proto.transition?.cluster?.id ?? null,
      inLabel: window.proto.transition?.cluster?.label ?? null,
      hasCell: Boolean(window.proto.cell),
      sharpCount: window.proto.cell?.bytes?.sharpCount ?? 0,
      netRequests: window.proto.net.requests,
    }));
  }

  await ctx.close();
  return { tag, viewport, info, shots, interiorCheck, pageErrors, badResponses };
}

const browser = await chromium.launch({
  headless: true,
  args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'],
});

try {
  const repPath = '/data2/latent-basemap-research/local-surgery-20261123/r2/b6_hunt_world/screenshots_report.json';
  const prev = fs.existsSync(repPath) ? JSON.parse(fs.readFileSync(repPath, 'utf8')) : { world: WORLD, url: URL };
  if (MODE === 'both' || MODE === 'desktop') {
    prev.desktop = await runViewport(browser, 'desktop', { width: 1440, height: 900 });
  }
  if (MODE === 'both' || MODE === 'phone') {
    prev.phone = await runViewport(browser, 'phone', { width: 390, height: 844 });
  }
  fs.writeFileSync(repPath, JSON.stringify(prev, null, 2));
  console.log('SUMMARY:', JSON.stringify({
    desktopErrors: prev.desktop?.pageErrors?.length ?? null,
    desktopBadHttp: prev.desktop?.badResponses?.length ?? null,
    phoneErrors: prev.phone?.pageErrors?.length ?? null,
    phoneBadHttp: prev.phone?.badResponses?.length ?? null,
    interiorCheck: prev.desktop?.interiorCheck ?? null,
  }));
} finally {
  await browser.close();
}
