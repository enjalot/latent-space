/**
 * Round 5 automated Playwright screenshots for `surgery-r5-seq-e3dbal-flat`:
 *   http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r5-viewer/#world=surgery-r5-seq-e3dbal-flat
 *
 * Captures desktop (1440x900) and phone (390x844) views covering:
 *   - Round 4's room set (overview, 1 room per arriving dataset, 3 untouched MONET rooms 0/100/500)
 *   - Interiors of:
 *       1. Former room 1805 ("Heraldic Civic Seals") -> its primary R5 descendant room(s)
 *       2. Former histopathology room 1846 (9 leaves in R4) -> its primary R5 descendant room
 *       3. Largest galaxy (gz2) room in R5
 *       4. First nct_crc room (matching R4's interior entry)
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require('/home/enjalot/code/trajectory-lab-mobile-pr/node_modules/playwright');

const WORLD = 'surgery-r5-seq-e3dbal-flat';
const URL = `http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r5-viewer/#world=${WORLD}`;
const OUT_DIR = '/data2/hunt-lab/cluster/surgery-view/shots';
const SUM_PATH = '/data2/latent-basemap-research/local-surgery-20261123/r5/hunt_world/r5_hunt_summary.json';
const TOP_PATH = `/data2/hunt-lab/cluster/${WORLD}/top.json`;
fs.mkdirSync(OUT_DIR, { recursive: true });

const r5h = JSON.parse(fs.readFileSync(SUM_PATH, 'utf8'));
const topDoc = JSON.parse(fs.readFileSync(TOP_PATH, 'utf8'));
const clusterById = new Map(topDoc.clusters.map((c) => [c.id, c]));

const regionTargets = r5h.per_dataset_summary
  .filter((x) => x.sample_cid !== null)
  .map((x) => ({ ds: x.dataset, cid: x.sample_cid, name: x.sample_name }));

// Identify the specific interior targets required by the plan
const lineage = r5h.r4_key_room_lineage || {};
const former1805Top = (lineage['1805'] || []).slice(0, 2).map((x) => x.r5_cid);
const former1846Top = (lineage['1846'] || []).slice(0, 1).map((x) => x.r5_cid);
const gz2Cids = (r5h.per_dataset_summary.find((x) => x.dataset === 'gz2') || {}).cids || [];
const largestGz2 = gz2Cids
  .map((cid) => ({ cid, count: clusterById.get(cid)?.count || 0 }))
  .sort((a, b) => b.count - a.count)[0]?.cid;

const interiorTargets = [];
const seenInt = new Set();
function addInt(tag, cid) {
  if (cid == null || seenInt.has(cid)) return;
  seenInt.add(cid);
  const c = clusterById.get(cid);
  interiorTargets.push({
    tag,
    cid,
    label: c?.label || `cluster-${cid}`,
    count: c?.count || 0,
    leaves: c?.interior?.leaves || 0,
    grid: c?.interior?.grid || 0,
  });
}
if (former1805Top[0] != null) addInt('former1805-primary', former1805Top[0]);
if (former1805Top[1] != null) addInt('former1805-second', former1805Top[1]);
if (former1846Top[0] != null) addInt('former1846-histology', former1846Top[0]);
if (largestGz2 != null) addInt('largest-gz2', largestGz2);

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

async function runViewport(browser, tag, viewport, skipExterior = false) {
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
  async function snap(name) {
    const fp = path.join(OUT_DIR, `r5-${tag}-${name}.png`);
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

  if (!skipExterior) {
    await snap('overview');
    for (const rt of regionTargets) {
      await approachClear(rt.cid, 2.7);
      await waitFrames(page, 2, 1000);
      await snap(`region-${rt.ds}-${rt.cid}`);
    }
    for (const cid of [0, 100, 500]) {
      await approachClear(cid, 2.7);
      await waitFrames(page, 2, 900);
      await snap(`untouched-monet-${cid}`);
    }
  } else {
    // Keep existing exterior shot paths in the report
    shots.push(path.join(OUT_DIR, `r5-${tag}-overview.png`));
    for (const rt of regionTargets) shots.push(path.join(OUT_DIR, `r5-${tag}-region-${rt.ds}-${rt.cid}.png`));
    for (const cid of [0, 100, 500]) shots.push(path.join(OUT_DIR, `r5-${tag}-untouched-monet-${cid}.png`));
  }

  // Enter each requested interior room cleanly: wait for interior assets (proto.cell) then scrub(1) to 'inside'
  const interiorChecks = [];
  for (const it of interiorTargets) {
    const inTrans = await page.evaluate(() => Boolean(window.proto.transition));
    if (inTrans) {
      await page.evaluate(() => {
        if (window.proto.transition?.scrub) window.proto.transition.scrub(0);
      });
      await waitFrames(page, 2, 400);
      const stillTrans = await page.evaluate(() => Boolean(window.proto.transition));
      if (stillTrans) {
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
        await waitFrames(page, 2, 500);
      }
    }
    await approachClear(it.cid, 2.5);
    await waitFrames(page, 2, 500);
    await page.evaluate((id) => window.proto.enterCluster(id), it.cid);
    await page.waitForFunction(
      (id) => window.proto.transition?.cluster?.id === id && Boolean(window.proto.cell),
      it.cid,
      { timeout: 60000 },
    );
    await page.evaluate(() => {
      if (window.proto.transition?.scrub) window.proto.transition.scrub(1);
    });
    await waitFrames(page, 3, 1000);
    await snap(`inside-${it.tag}-${it.cid}`);
    const chk = await page.evaluate(() => ({
      inCluster: window.proto.transition?.cluster?.id ?? null,
      inLabel: window.proto.transition?.cluster?.label ?? null,
      state: window.proto.transition?.state ?? null,
      hasCell: Boolean(window.proto.cell),
      sharpCount: window.proto.cell?.bytes?.sharpCount ?? 0,
      netRequests: window.proto.net.requests,
    }));
    interiorChecks.push({ target: it, check: chk });
  }

  await ctx.close();
  return { tag, viewport, info, shots, interiorChecks, pageErrors, badResponses };
}

async function runViewportFresh(tag, viewport, skipExterior = false) {
  const browser = await chromium.launch({
    headless: true,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'],
  });
  try {
    return await runViewport(browser, tag, viewport, skipExterior);
  } finally {
    await browser.close();
  }
}

const repPath = '/data2/latent-basemap-research/local-surgery-20261123/r5/hunt_world/screenshots_report.json';
const onlyArg = process.argv.includes('--only') ? process.argv[process.argv.indexOf('--only') + 1] : 'all';
const skipExtDesk = process.argv.includes('--skip-existing-desktop-exterior');
const rep = fs.existsSync(repPath)
  ? JSON.parse(fs.readFileSync(repPath, 'utf8'))
  : { world: WORLD, url: URL, regionTargets, interiorTargets };
rep.world = WORLD; rep.url = URL; rep.regionTargets = regionTargets; rep.interiorTargets = interiorTargets;
if (onlyArg === 'all' || onlyArg === 'desktop') {
  rep.desktop = await runViewportFresh('desktop', { width: 1440, height: 900 }, skipExtDesk);
  fs.writeFileSync(repPath, JSON.stringify(rep, null, 2));
}
if (onlyArg === 'all' || onlyArg === 'phone') {
  rep.phone = await runViewportFresh('phone', { width: 390, height: 844 }, false);
  fs.writeFileSync(repPath, JSON.stringify(rep, null, 2));
}
console.log('R5 SCREENSHOTS SUMMARY:', JSON.stringify({
  desktopShots: rep.desktop?.shots?.length ?? 0,
  desktopErrors: rep.desktop?.pageErrors?.length ?? null,
  desktopBadHttp: rep.desktop?.badResponses?.length ?? null,
  phoneShots: rep.phone?.shots?.length ?? 0,
  phoneErrors: rep.phone?.pageErrors?.length ?? null,
  phoneBadHttp: rep.phone?.badResponses?.length ?? null,
  desktopInteriors: (rep.desktop?.interiorChecks || []).map((x) => ({ tag: x.target.tag, cid: x.target.cid, hasCell: x.check.hasCell, label: x.check.inLabel })),
  phoneInteriors: (rep.phone?.interiorChecks || []).map((x) => ({ tag: x.target.tag, cid: x.target.cid, hasCell: x.check.hasCell, label: x.check.inLabel })),
}, null, 2));
