// Run on Studio with Chrome and PLAYWRIGHT set. Arguments are viewer URL and output directory.
const { chromium } = require('../../../tools/playwright.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const [url, out, mode] = process.argv.slice(2);
fs.mkdirSync(out, { recursive: true });

async function check(browser, touch) {
  const label = touch ? 'phone' : 'desktop';
  const page = await browser.newPage({
    viewport: touch ? { width: 390, height: 844 } : { width: 1440, height: 900 },
    deviceScaleFactor: touch ? 3 : 1, hasTouch: touch, isMobile: touch,
  });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (/GL_INVALID|Shader Error|WebGL:/.test(m.text())) errors.push(m.text()); });
  const shot = name => page.screenshot({ path: out + '/' + label + '-' + name + '.png' });
  const flight = mode === '--flight';
  if (flight) {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });
  }
  await page.goto(url);
  await page.waitForFunction(() => window.proto && proto.stage.stats.frames > 90, null, { timeout: 60000 });
  const start = await page.evaluate(() => {
    const gl = proto.stage.renderer.getContext();
    return {
      gpu: gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL),
      buffer: [gl.drawingBufferWidth, gl.drawingBufferHeight], marks: loadMarks.t,
      tier: tilesStats.tier, triangles: proto.stage.stats.triangles, calls: proto.stage.stats.calls,
    };
  });
  console.log(label, start);
  assert.match(start.gpu, /Apple.*Metal|Metal.*Apple/);
  if (flight) {
    // Wall-clock frame intervals, independent of the simulation's clamped dt.
    console.log('flight', await page.evaluate(async () => {
      const frames = [], triangles = [], from = proto.stage.camera.position.clone();
      const target = proto.top.items[Math.min(500, proto.top.items.length - 1)].position;
      const to = from.clone().fromArray(target), pos = from.clone();
      const start = await new Promise(requestAnimationFrame);
      let t = start;
      while (t - start < 6000) {
        proto.lookFrom(pos.lerpVectors(from, to, .94 * (t - start) / 6000).toArray(), target);
        const next = await new Promise(requestAnimationFrame);
        frames.push(next - t); triangles.push(proto.stage.stats.triangles);
        t = next;
      }
      function summary(a) {
        a.sort((x, y) => x - y);
        return { median: a[Math.floor(a.length * .5)], p95: a[Math.floor(a.length * .95)],
          max: a.at(-1), mean: a.reduce((x, y) => x + y) / a.length };
      }
      return { frameMs: summary(frames), triangles: summary(triangles), buffer: [proto.stage.renderer.domElement.width, proto.stage.renderer.domElement.height] };
    }));
    assert.deepEqual(errors, []);
    await page.close();
    return;
  }
  await shot('overview');
  if (touch) {
    if (await page.isVisible('#more')) {
      await page.tap('#more');
      await page.waitForSelector('#description', { timeout: 2000 });
      await page.tap('#more');
      await page.waitForSelector('#description', { state: 'hidden', timeout: 2000 });
    }
    for (const [width, height] of [[320, 568], [844, 390], [390, 844]]) {
      await page.setViewportSize({ width, height });
      await page.waitForFunction(r => Math.abs(proto.stage.camera.aspect - r) < .001, width / height);
      assert.ok(await page.evaluate(() => {
        const rect = id => document.getElementById(id).getBoundingClientRect();
        const a = rect('hudtag');
        return ['stick', 'lift'].every(id => {
          const b = rect(id);
          return a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top;
        });
      }), 'readout overlaps flight controls at ' + width);
      if (width !== 390) await shot(String(width));
    }
    const cdp = await page.context().newCDPSession(page);
    const send = (type, touchPoints) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints });
    const pos = await page.evaluate(() => proto.stage.camera.position.toArray());
    await send('touchStart', [{ x: 58, y: 780 }]);
    await send('touchMove', [{ x: 58, y: 735 }]);
    await page.waitForFunction(p => proto.stage.camera.position.toArray().some((x, i) => Math.abs(x - p[i]) > 1), pos);
    await send('touchEnd', []);
  }
  const id = await page.evaluate(() => proto.top.solidItems[0].cluster.id);
  await page.evaluate(id => proto.approach(id, 3), id);
  await page.waitForTimeout(1800);
  await shot('near');
  console.log(label, 'near', await page.evaluate(() => proto.stage.stats));
  await page.evaluate(id => proto.enterCluster(id), id);
  await page.waitForFunction(() => proto.transition?.state === 'inside');
  await page.waitForTimeout(650);
  await shot('inside');
  if (touch) await page.tap('#exit');
  else await page.keyboard.press('Escape');
  await page.waitForFunction(() => !proto.transition);
  await page.evaluate(() => proto.knobs.set('surface', 'atlas'));
  await page.waitForFunction(() => proto.top.sharpCount === 0 && proto.top.solid.mesh.geometry.instanceCount > 0);
  assert.deepEqual(errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', args: ['--use-angle=metal', '--enable-gpu'] });
  try { for (const touch of (mode === '--flight' ? [true] : [true, false])) await check(browser, touch); }
  finally { await browser.close(); }
})();
