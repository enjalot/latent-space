/**
 * Side-by-side Playwright verification & comparison screenshots:
 *   - R5 Baseline: http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r5-viewer/#world=surgery-r5-seq-e3dbal-flat
 *   - R6 Outskirts: http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r6-outskirts-viewer/#world=surgery-r6-outskirts-e3dbal-flat
 *
 * Captures:
 *   1. Identical-camera unmodified overviews (front-3/4 and elevated-3/4) for R5 and R6
 *   2. Projected 2D-annotated overviews showing where each of the 7 arriving collections sits in R5 vs R6
 *   3. Close-ups of R6's 4 outskirt islands + interior dock + 1 interior entry + 1 untouched MONET room
 *   4. Verifies 0 console/page errors and 0 HTTP >= 400 errors on R6 viewer
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require('/home/enjalot/code/trajectory-lab-mobile-pr/node_modules/playwright');

const OUT_DIR = '/data2/latent-basemap-research/local-surgery-20261123/r6_outskirts/screenshots';
fs.mkdirSync(OUT_DIR, { recursive: true });

const R5_URL = 'http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r5-viewer/#world=surgery-r5-seq-e3dbal-flat';
const R6_URL = 'http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-r6-outskirts-viewer/#world=surgery-r6-outskirts-e3dbal-flat';

const DS_META = {
  bl250k:    { label: 'BL 250k (interior)',    color: '#22d3ee' },
  prelinger: { label: 'Prelinger (interior)',  color: '#eab308' },
  rxrx1:     { label: 'RxRx1 Microscopy',      color: '#a855f7' },
  rxrx3:     { label: 'RxRx3 Microscopy',      color: '#f97316' },
  nct_crc:   { label: 'NCT-CRC Histology',     color: '#f43f5e' },
  gz2:       { label: 'Galaxy Zoo 2',          color: '#38bdf8' },
  nih_cxr:   { label: 'NIH Chest X-Rays',      color: '#10b981' },
};

async function waitFrames(page, n = 4, extraMs = 1200) {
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

async function openViewer(browser, url, viewport = { width: 1440, height: 900 }) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const pageErrors = [];
  const consoleErrors = [];
  const badResponses = [];
  page.on('pageerror', (e) => pageErrors.push(String(e)));
  page.on('console', (m) => {
    if (m.type() === 'error') consoleErrors.push(m.text());
  });
  page.on('response', (r) => {
    if (r.status() >= 400 && !r.url().includes('favicon')) {
      badResponses.push(`${r.status()} ${r.url()}`);
    }
  });

  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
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
  await waitFrames(page, 4, 1500);
  return { ctx, page, pageErrors, consoleErrors, badResponses };
}

async function setCamera(page, pos, target) {
  await page.evaluate(({ p, t }) => {
    const cam = window.proto.stage.camera;
    cam.position.set(p[0], p[1], p[2]);
    cam.lookAt(t[0], t[1], t[2]);
    cam.updateMatrixWorld(true);
    window.proto.stage.renderOnce();
  }, { p: pos, t: target });
  await waitFrames(page, 2, 800);
}

async function snap(page, filename) {
  const fp = path.join(OUT_DIR, filename);
  await page.evaluate(() => { window.proto.stage.stop(); window.proto.stage.renderOnce(); });
  await page.screenshot({ path: fp, timeout: 120000, animations: 'disabled' });
  await page.evaluate(() => { window.proto.stage.start(); });
  console.log(`saved ${fp}`);
  return fp;
}

async function getProjectedDomainPositions(page) {
  return page.evaluate((dsMeta) => {
    const cam = window.proto.stage.camera;
    cam.updateMatrixWorld(true);
    const w = window.innerWidth, h = window.innerHeight;
    const byDs = {};
    for (const it of window.proto.top.items) {
      const c = it.cluster;
      if (c.id < 1805) continue;
      const ds = (c.labels && c.labels[1]) || 'unknown';
      if (!byDs[ds]) byDs[ds] = { pts: [], cids: [] };
      const v = { x: it.position[0], y: it.position[1], z: it.position[2] };
      // Project via camera.projectionMatrix * camera.matrixWorldInverse
      const p4 = [v.x, v.y, v.z, 1.0];
      const mv = cam.matrixWorldInverse.elements;
      const vx = mv[0]*p4[0] + mv[4]*p4[1] + mv[8]*p4[2] + mv[12];
      const vy = mv[1]*p4[0] + mv[5]*p4[1] + mv[9]*p4[2] + mv[13];
      const vz = mv[2]*p4[0] + mv[6]*p4[1] + mv[10]*p4[2] + mv[14];
      const pm = cam.projectionMatrix.elements;
      const cx = pm[0]*vx + pm[4]*vy + pm[8]*vz + pm[12];
      const cy = pm[1]*vx + pm[5]*vy + pm[9]*vz + pm[13];
      const cz = pm[2]*vx + pm[6]*vy + pm[10]*vz + pm[14];
      const cw = pm[3]*vx + pm[7]*vy + pm[11]*vz + pm[15];
      const sx = (cx / cw * 0.5 + 0.5) * w;
      const sy = (-cy / cw * 0.5 + 0.5) * h;
      byDs[ds].pts.push([sx, sy, v.x, v.y, v.z]);
      byDs[ds].cids.push(c.id);
    }
    const out = {};
    for (const [ds, obj] of Object.entries(byDs)) {
      const n = obj.pts.length;
      const mx = obj.pts.reduce((s, p) => s + p[0], 0) / n;
      const my = obj.pts.reduce((s, p) => s + p[1], 0) / n;
      out[ds] = {
        n,
        screen: [Math.round(mx), Math.round(my)],
        allScreen: obj.pts.map((p) => [Math.round(p[0]), Math.round(p[1])]),
        meta: dsMeta[ds] || { label: ds, color: '#ffffff' },
      };
    }
    return out;
  }, DS_META);
}

async function getMonetCenter(page) {
  return page.evaluate(() => {
    const items = window.proto.top.items;
    let sx = 0, sy = 0, sz = 0, n = 0;
    for (const it of items) {
      if (it.cluster.id >= 1805) continue;
      sx += it.position[0]; sy += it.position[1]; sz += it.position[2]; n++;
    }
    return [sx / n, sy / n, sz / n];
  });
}

async function approachClear(page, cid, radii = 2.8) {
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

const browser = await chromium.launch({
  headless: true,
  args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'],
});

try {
  // 1. Open R6 first to get the shared MONET center and define identical overview cameras
  const r6 = await openViewer(browser, R6_URL);
  const center = await getMonetCenter(r6.page);
  // Two identical overview cameras framing the entire ~800-radius coastal ring clearly:
  //   Cam A (front-angled): looking from +Z slightly elevated
  //   Cam B (top-3/4): looking from high +Y/+Z to reveal all 4 quadrants cleanly
  const camFront = [center[0] + 260, center[1] + 220, center[2] + 2250];
  const camTop = [center[0] + 150, center[1] + 1850, center[2] + 1350];

  await setCamera(r6.page, camFront, center);
  const r6Front = await snap(r6.page, 'r6-overview-front.png');
  const r6ProjFront = await getProjectedDomainPositions(r6.page);

  await setCamera(r6.page, camTop, center);
  const r6Top = await snap(r6.page, 'r6-overview-top.png');
  const r6ProjTop = await getProjectedDomainPositions(r6.page);

  // Close-ups of R6's key islands + untouched MONET room + 1 interior entry
  const r6Sum = JSON.parse(fs.readFileSync('/data2/latent-basemap-research/local-surgery-20261123/r6_outskirts/hunt_world/r6_hunt_summary.json', 'utf8'));
  const closeups = {};
  for (const dsRow of r6Sum.per_dataset_summary) {
    if (dsRow.sample_cid == null) continue;
    await approachClear(r6.page, dsRow.sample_cid, 3.2);
    await waitFrames(r6.page, 3, 1000);
    closeups[dsRow.dataset] = await snap(r6.page, `r6-island-${dsRow.dataset}-${dsRow.sample_cid}.png`);
  }
  await approachClear(r6.page, 0, 2.7);
  await waitFrames(r6.page, 3, 900);
  closeups.monet0 = await snap(r6.page, 'r6-untouched-monet-0.png');

  // Verify entering an outskirt room interior cleanly (e.g. gz2 sample room)
  const gz2Cid = r6Sum.per_dataset_summary.find((x) => x.dataset === 'gz2')?.sample_cid;
  let interiorCheck = null;
  if (gz2Cid != null) {
    await approachClear(r6.page, gz2Cid, 2.5);
    await waitFrames(r6.page, 2, 500);
    await r6.page.evaluate((id) => window.proto.enterCluster(id), gz2Cid);
    await r6.page.waitForFunction(
      (id) => window.proto.transition?.cluster?.id === id && Boolean(window.proto.cell),
      gz2Cid,
      { timeout: 60000 },
    );
    await r6.page.evaluate(() => { if (window.proto.transition?.scrub) window.proto.transition.scrub(1); });
    await waitFrames(r6.page, 3, 1000);
    closeups.inside_gz2 = await snap(r6.page, `r6-inside-gz2-${gz2Cid}.png`);
    interiorCheck = await r6.page.evaluate(() => ({
      id: window.proto.transition?.cluster?.id ?? null,
      label: window.proto.transition?.cluster?.label ?? null,
      hasCell: Boolean(window.proto.cell),
    }));
  }

  const r6Errors = { pageErrors: r6.pageErrors, consoleErrors: r6.consoleErrors, badResponses: r6.badResponses };
  await r6.ctx.close();

  // 2. Open R5 Baseline with the EXACT SAME two overview cameras!
  const r5 = await openViewer(browser, R5_URL);
  await setCamera(r5.page, camFront, center);
  const r5Front = await snap(r5.page, 'r5-overview-front.png');
  const r5ProjFront = await getProjectedDomainPositions(r5.page);

  await setCamera(r5.page, camTop, center);
  const r5Top = await snap(r5.page, 'r5-overview-top.png');
  const r5ProjTop = await getProjectedDomainPositions(r5.page);

  const r5Errors = { pageErrors: r5.pageErrors, consoleErrors: r5.consoleErrors, badResponses: r5.badResponses };
  await r5.ctx.close();

  const report = {
    center,
    camFront,
    camTop,
    shots: { r5Front, r6Front, r5Top, r6Top, closeups },
    projections: { r5ProjFront, r6ProjFront, r5ProjTop, r6ProjTop },
    interiorCheck,
    r6Errors,
    r5Errors,
  };
  fs.writeFileSync(path.join(OUT_DIR, 'compare_report.json'), JSON.stringify(report, null, 2));
  console.log('COMPARE SCREENSHOTS DONE:', JSON.stringify({
    r6PageErrors: r6Errors.pageErrors.length,
    r6ConsoleErrors: r6Errors.consoleErrors.length,
    r6BadHttp: r6Errors.badResponses.length,
    r5PageErrors: r5Errors.pageErrors.length,
    interiorCheck,
  }, null, 2));
} finally {
  await browser.close();
}
