// Real-bundle integration check. Serve a review copy through the existing loopback server.
// PLAYWRIGHT=<folder> node test/audio-detail.mjs [http://127.0.0.1:5240/hunt-lab/hexmap/]
import assert from 'node:assert/strict';
import pw from '../../../tools/playwright.cjs';
const browser = await pw.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const requests = [], errors = [];
  page.on('request', r => requests.push(r.url())); page.on('pageerror', e => errors.push(e.message));
  await page.goto(`${process.argv[2] || 'http://127.0.0.1:5240/hunt-lab/hexmap/'}#map=audioxl`);
  await page.waitForFunction(() => window.hexmap?.AUD?.getState().wfReady);
  await page.evaluate(async () => { await hexmap.openList(6); hexmap.setHexW(128, hexmap.B.cells.x[6], hexmap.B.cells.y[6]); });
  await page.waitForSelector('.l-source-load');
  if (await page.evaluate(() => !!hexmap.B.manifest.naming_v3)) {
    await page.waitForFunction(() => document.querySelector('.l-title').textContent === 'Crowd voices and shouts');
    assert.match(await page.locator('.l-group').textContent(), /representative captions/);
  }
  assert(requests.some(u => /\/opus\/meta\//.test(u)));
  assert(!requests.some(u => u.includes('opus_meta.json.gz')));
  assert(!requests.some(u => u.includes('youtube-nocookie.com')));
  // Deterministic provider frame; this checks embed construction, not third-party availability.
  await page.route('https://www.youtube-nocookie.com/**', r => r.fulfill({ body: '<html>Player fixture</html>', contentType: 'text/html' }));
  await page.locator('.l-source-load').click();
  assert.match(await page.locator('.l-source iframe').getAttribute('src'), /start=\d+/);
  await page.locator('.l-aud-play').click();
  await page.waitForFunction(() => hexmap.AUD.getState().playing);
  assert.equal(await page.locator('.l-source iframe').count(), 0);
  assert.equal(await page.evaluate(() => hexmap.AUD.getWaveform(6).bins.length), 192);
  await page.locator('.l-inspect').first().click();
  // the recording opens inside its own row, below the cell's preview card, and its player loads without a second click
  assert.equal(await page.locator('.l-rows li.l-selected > .l-source-inline').count(), 1);
  assert.equal(await page.locator('.l-rows .l-source-inline .l-source-load').count(), 0);
  assert(await page.evaluate(() => { const c = document.querySelector('.l-preview'), r = document.querySelector('.l-rows'); return c.getBoundingClientRect().bottom <= r.getBoundingClientRect().top; }));
  await page.locator('.l-inspect').first().click();
  assert.equal(await page.locator('.l-rows .l-source-inline').count(), 0);
  await page.locator('.l-inspect').first().click();
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
  assert(await page.evaluate(() => { const e = document.querySelector('.l-body'); return e.scrollHeight > e.clientHeight; }));
  await page.locator('.l-x').click();
  await page.waitForTimeout(150);
  assert.equal(await page.evaluate(() => hexmap.AUD.getState().playing), false);
  assert.equal(await page.locator('.l-source iframe').count(), 0);
  assert.deepEqual(errors, []);
  console.log('Audio detail: small metadata reads, lazy preview embed, inline recording, playback, 192-bin waveform, mobile scrolling and cleanup passed');
} finally { await browser.close(); }
