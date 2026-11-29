// Measurements for the grid prototype: node measure.mjs [base url] > measurements.json
// Headless chrome-headless-shell, SwiftShader software GL on the desktop CPU. This is NOT a phone and NOT a GPU:
// frame times rank fill cost only. Bytes, requests, draw calls and triangles are exact (fresh context, no cache).
import { createRequire } from 'node:module';
import { readdirSync } from 'node:fs';
import os from 'node:os';
const require = createRequire('/home/enjalot/code/latent-basemap/web/');
const { chromium } = require('playwright-core');
const cache = `${process.env.HOME}/.cache/ms-playwright`;
const dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
const executablePath = `${cache}/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`;
const base = process.argv[2] || 'http://gsv.local:8800/hunt-lab/grid-proto/';
const browser = await chromium.launch({ executablePath, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const ready = 'window.proto && document.getElementById("loading").classList.contains("gone")';
// median ms of render + glFinish + a 1-pixel readback over n frames (the page's own loop keeps running)
const frameMs = n => `(() => { const s = proto.stage, gl = s.renderer.getContext(), px = new Uint8Array(4), t = [];
  for (let i = 0; i < 3; i++) { s.renderOnce(1e-4); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); }
  for (let i = 0; i < ${n}; i++) { const a = performance.now(); s.renderOnce(1e-4); gl.finish(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); t.push(performance.now() - a); }
  t.sort((a, b) => a - b); return { median: +t[t.length >> 1].toFixed(1), p90: +t[Math.floor(t.length * .9)].toFixed(1), calls: s.renderer.info.render.calls, triangles: s.renderer.info.render.triangles }; })()`;
async function open(hash, viewport = { width: 1280, height: 720 }, dpr = 1, touch = false) {
  const context = await browser.newContext({ viewport, deviceScaleFactor: dpr, hasTouch: touch, isMobile: touch });
  const page = await context.newPage(); const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)); });
  page.on('pageerror', e => errors.push(String(e).slice(0, 200)));
  const t0 = Date.now();
  await page.goto(base + hash, { waitUntil: 'load' }); await page.waitForFunction(ready, null, { timeout: 90000 });
  const readyMs = Date.now() - t0;
  await page.evaluate('proto.knobs.setOpen(false)'); await page.waitForTimeout(600);
  return { page, context, errors, readyMs };
}
const out = { when: new Date().toISOString(), renderer: 'chrome-headless-shell + SwiftShader (software GL), not a phone, not a GPU', load1: os.loadavg()[0], worlds: {} };
for (const world of ['world-v1', 'world-v1-alt']) {
  const { page, context, errors, readyMs } = await open(`#world=${world}`);
  const top = await page.evaluate(`({ bytes: proto.net.top, requests: proto.net.requests, blocks: proto.world.count,
    resources: performance.getEntriesByType('resource').map(e => [e.name.split('/').slice(-2).join('/'), e.transferSize]) })`);
  const w = { readyMs, top, frame: {} };
  w.frame.startView = await page.evaluate(frameMs(30));
  for (const fill of [1, 0.62, 0.4]) { await page.evaluate(`proto.knobs.set('fill', ${fill})`); await page.waitForTimeout(300); w.frame[`fill ${fill}`] = await page.evaluate(frameMs(20)); }
  await page.evaluate(`proto.knobs.set('fill', 0.62); proto.knobs.set('look', 'interior')`); await page.waitForTimeout(400); w.frame.roomLook = await page.evaluate(frameMs(20));
  await page.evaluate(`proto.knobs.set('look', 'mosaic')`); await page.waitForTimeout(300);
  // enter a spread of blocks, smallest to largest
  const ids = await page.evaluate(`(() => { const b = proto.world.blocks.slice().sort((a, b) => a.count - b.count); return [0, .1, .25, .4, .5, .6, .75, .9, .97, 1].map(q => b[Math.round(q * (b.length - 1))].id); })()`);
  w.blocks = [];
  for (const id of ids) {
    const r = await page.evaluate(`new Promise(res => { const b = proto.world.blocks.find(x => x.id === ${id}), c = proto.world.centre(b);
      proto.lookFrom([c.x + 14, c.y + 6, c.z + 40], [c.x, c.y, c.z]); const before = proto.net.wire, t0 = performance.now(); let held = 0;
      proto.enterBlock(${id}); const tr = proto.transition;
      const tick = () => { if (tr.held) held += 16; if (tr.state === 'inside') res({ id: ${id}, count: b.count, leaves: b.interior.leaves, g: b.interior.g, enterMs: Math.round(performance.now() - t0), heldMs: held, bytesAtArrival: proto.net.wire - before, before }); else requestAnimationFrame(tick); };
      tick(); })`);
    await page.waitForTimeout(2500);
    Object.assign(r, await page.evaluate(`({ bytesAfterDwell: proto.net.wire - ${r.before}, sharp: proto.room.bytes.sharpCount, sharpBytes: proto.room.bytes.sharp })`));
    r.frame = await page.evaluate(frameMs(15)); delete r.before;
    await page.evaluate('proto.leave()'); await page.waitForFunction('proto.idle', null, { timeout: 180000 }); await page.waitForTimeout(300);
    console.error(world, JSON.stringify(r));
    w.blocks.push(r);
  }
  w.errors = errors; out.worlds[world] = w; await context.close();
}
{ // phone portrait viewport (still software GL)
  const { page, context, errors } = await open('', { width: 390, height: 844 }, 2, true);
  out.phoneViewport = { viewport: '390x844 @2x', top: await page.evaluate(frameMs(20)), errors };
  await page.evaluate(`(() => { const b = proto.world.blocks[5], c = proto.world.centre(b); proto.lookFrom([c.x + 14, c.y + 6, c.z + 40], [c.x, c.y, c.z]); proto.enterBlock(5); })()`);
  await page.waitForFunction('proto.transition && proto.transition.state === "inside"', null, { timeout: 60000 }); await page.waitForTimeout(2000);
  out.phoneViewport.inside = await page.evaluate(frameMs(15)); await context.close();
}
await browser.close();
console.log(JSON.stringify(out, null, 1));
