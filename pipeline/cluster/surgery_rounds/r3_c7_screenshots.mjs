/**
 * Round 3 — C7 automated Playwright screenshots for the 7-domain sequential hunt world:
 *   http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r3-viewer/#world=surgery-r3-seq-e3dbal-flat
 * Captures desktop (1440x900) and phone (390x844) views at:
 *   - Overview
 *   - One representative new room from EVERY arriving dataset (read from c7_summary.json!)
 *   - Three untouched MONET rooms (0, 100, 500)
 *   - Interior entry into one new room (desktop) to verify interior atlas + HTTP 206 blob thumb fetch
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require('/home/enjalot/code/trajectory-lab-mobile-pr/node_modules/playwright');

const WORLD = 'surgery-r3-seq-e3dbal-flat';
const URL = `http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r3-viewer/#world=${WORLD}`;
const OUT_DIR = '/data2/hunt-lab/cluster/surgery-view/shots';
const SUM_PATH = '/data2/latent-basemap-research/local-surgery-20261123/r3/c7_hunt_world/c7_summary.json';
fs.mkdirSync(OUT_DIR, { recursive: true });

const c7 = JSON.parse(fs.readFileSync(SUM_PATH, 'utf8'));
const regionTargets = c7.per_arrival_cumulative
  .filter((x) => x.sample_cid !== null)
  .map((x) => ({ ds: x.dataset, cid: x.sample_cid, name: x.sample_name }));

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
    midFits: window.tilesStats?.midFits ?? null,
    maxTexture: window.tilesStats?.maxTexture ?? null,
  }));

  const shots = [];
  const RESUME = process.env.RESUME === '1';
  async function snap(name) {
    const fp = path.join(OUT_DIR, `r3-c7-${tag}-${name}.png`);
    if (RESUME && fs.existsSync(fp) && fs.statSync(fp).size > 10000) {
      shots.push(fp);
      console.log(`reused ${fp}`);
      return;
    }
    await page.evaluate(() => { window.proto.stage.stop(); window.proto.stage.renderOnce(); });
    await page.screenshot({ path: fp, timeout: 120000, animations: 'disabled' });
    await page.evaluate(() => { window.proto.stage.start(); });
    shots.push(fp);
    console.log(`saved ${fp}`);
  }

  async function approachClear(cid, radii = 2.7) {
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

  await snap('overview');
  for (const rt of regionTargets) {
    await approachClear(rt.cid, 2.7);
    await waitFrames(page, 2, 1600);
    await snap(`region-${rt.ds}-${rt.cid}`);
  }
  for (const cid of [0, 100, 500]) {
    await approachClear(cid, 2.7);
    await waitFrames(page, 2, 1400);
    await snap(`untouched-monet-${cid}`);
  }

  let interiorCheck = null;
  if (tag === 'desktop' && regionTargets.length > 0) {
    const enterId = regionTargets[2]?.cid ?? regionTargets[0].cid; // nct_crc histopathology room!
    await approachClear(enterId, 2.5);
    await waitFrames(page, 2, 1000);
    await page.evaluate((id) => window.proto.enterCluster(id), enterId);
    await waitFrames(page, 4, 2500);
    await snap(`inside-${enterId}`);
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

async function runViewportFresh(tag, viewport) {
  const browser = await chromium.launch({
    headless: true,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'],
  });
  try {
    return await runViewport(browser, tag, viewport);
  } finally {
    await browser.close();
  }
}

const rep = { world: WORLD, url: URL, regionTargets };
rep.desktop = await runViewportFresh('desktop', { width: 1440, height: 900 });
rep.phone = await runViewportFresh('phone', { width: 390, height: 844 });
fs.writeFileSync('/data2/latent-basemap-research/local-surgery-20261123/r3/c7_hunt_world/screenshots_report.json', JSON.stringify(rep, null, 2));
console.log('C7 SCREENSHOTS SUMMARY:', JSON.stringify({
  desktopErrors: rep.desktop.pageErrors.length,
  desktopBadHttp: rep.desktop.badResponses.length,
  phoneErrors: rep.phone.pageErrors.length,
  phoneBadHttp: rep.phone.badResponses.length,
  interiorCheck: rep.desktop.interiorCheck,
}));
