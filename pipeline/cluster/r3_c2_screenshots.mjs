/**
 * Round 3 — C2: Capture 3 fixed-camera screenshots (front, side, top) per tier and rule
 * from `/data2/hunt-lab/cluster/surgery-view/index.html?world=surgery-r3-c2-<tier>-<rule>`!
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require('/home/enjalot/code/trajectory-lab-mobile-pr/node_modules/playwright');

const OUT_DIR = '/data2/hunt-lab/cluster/surgery-view/shots';
fs.mkdirSync(OUT_DIR, { recursive: true });

const TIERS = ['t1', 't2b_bl', 't3_rxrx1', 't3_rxrx3'];
const RULES = ['1b', '1c', '1e', '1r'];
const CAMS = [
  ['front', [155.0, 1.30, 0.0]],
  ['side', [155.0, 1.30, Math.PI / 2]],
  ['top', [155.0, 0.18, 0.0]],
];

const browser = await chromium.launch({
  headless: true,
  args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'],
});

const report = [];
try {
  const ctx = await browser.newContext({ viewport: { width: 960, height: 720 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  for (const tier of TIERS) {
    for (const rule of RULES) {
      const world = `r3-c2-${tier}-${rule}`;
      const url = `http://127.0.0.1:8800/hunt-lab/data/cluster/surgery-view/index.html?tier=${world}`;
      const errs = [];
      page.removeAllListeners('pageerror');
      page.on('pageerror', (e) => errs.push(String(e)));
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForFunction(() => window.__SURGERY_READY === true, null, { timeout: 30000 });
      await page.waitForTimeout(400);
      for (const [camName, sph] of CAMS) {
        await page.evaluate((s) => {
          const c = window.__SURGERY_CONTROLS;
          if (c) {
            c.target.set(0, 0, 0);
            c.tTarget.set(0, 0, 0);
            c.sph.set(s[0], s[1], s[2]);
            c.tSph.set(s[0], s[1], s[2]);
            c.update();
          }
        }, sph);
        await page.waitForTimeout(300);
        const fp = path.join(OUT_DIR, `r3-c2-${tier}-${rule}-${camName}.png`);
        await page.screenshot({ path: fp, timeout: 30000 });
      }
      report.push({ world, errs });
      console.log(`captured 3 cameras for ${world} (errs=${errs.length})`);
    }
  }
  await ctx.close();
} finally {
  await browser.close();
}
fs.writeFileSync('/data2/latent-basemap-research/local-surgery-20261123/r3/c2_rim/c2_shots_report.json', JSON.stringify(report, null, 2));
console.log('C2_SHOTS_DONE:', report.length, 'worlds,', report.reduce((a, b) => a + b.errs.length, 0), 'errors');
