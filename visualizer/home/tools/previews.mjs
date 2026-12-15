// Animated previews for the home page, captured from the real viewers frame by frame (the camera is set exactly for
// every frame, the page is left to settle, then photographed), and encoded as short H.264 loops with a still poster.
//
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node visualizer/home/tools/previews.mjs <name> [<name> ...]   # one card
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node visualizer/home/tools/previews.mjs all
//   options: --fps 30  --crf 31  --keep (keep the frames)  --frames <dir> (scratch, default /data2/hunt-lab/cache/home-previews)
//
// Names, destinations, viewer addresses and any per-preview crf are in previews.json beside this file. Writes visualizer/home/assets/previews/
// <name>.mp4 and <name>.webp (the first frame, the poster). Hexagon maps and photo grids: whole map, a smooth zoom and pan
// to the destination (van Wijk and Nuij), a slow drift, back out the same way, and the loop ends where it started. 3D
// worlds: a sway around the world's centre (the page can scrub it with the pointer, so key frames are frequent).
// Needs the viewers served (the bases in previews.json) and ffmpeg with libx264: FFMPEG=<path>, else the static build
// from the imageio-ffmpeg package (fetched by uvx).
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, rmSync, copyFileSync, statSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const pw = require('../../../tools/playwright.cjs');
const CONF = JSON.parse(readFileSync(path.join(HERE, 'previews.json'), 'utf8'));
const OUT = path.join(HERE, '..', 'assets', 'previews');

const argv = process.argv.slice(2);
const opt = (k, d) => { const i = argv.indexOf('--' + k); return i >= 0 ? argv[i + 1] : d; };
const FPS = +opt('fps', 30), CRF = +opt('crf', 31), KEEP = argv.includes('--keep');
const SCRATCH = opt('frames', '/data2/hunt-lab/cache/home-previews');
const WITH_VALUE = ['--fps', '--crf', '--frames'];
const names = argv.filter((a, i) => !a.startsWith('--') && !WITH_VALUE.includes(argv[i - 1]));
const todo = names.includes('all') ? Object.keys(CONF.previews) : names;
if (!todo.length) { console.error('which previews? ' + Object.keys(CONF.previews).join(' ') + ' | all'); process.exit(1); }
for (const n of todo) if (!CONF.previews[n]) { console.error('unknown preview ' + n); process.exit(1); }

function ffmpegPath() {
  if (process.env.FFMPEG) return process.env.FFMPEG;
  const r = spawnSync('uvx', ['--from', 'imageio-ffmpeg', 'python', '-c', 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'], { encoding: 'utf8' });
  const p = r.stdout.trim().split('\n').pop();
  if (!p) throw new Error('no ffmpeg: set FFMPEG=<path to an ffmpeg with libx264>');
  return p;
}

// ---- the camera path -----------------------------------------------------------------------------------------------
const ease = u => 0.5 - 0.5 * Math.cos(Math.PI * Math.max(0, Math.min(1, u)));
/** van Wijk and Nuij's smooth zoom and pan from (c0, k0) to (c1, k1); k = screen px per map unit, V = viewport px.
 *  Returns f(u), u in 0..1 of the path length, giving { x, y, k }. */
function zoomPan(c0, k0, c1, k1, V, rho = 1.42) {
  const w0 = V / k0, w1 = V / k1, dx = c1[0] - c0[0], dy = c1[1] - c0[1], u1 = Math.hypot(dx, dy);
  if (u1 < 1e-6 * Math.min(w0, w1)) {
    const S = Math.log(w1 / w0) / rho;
    return u => ({ x: c0[0], y: c0[1], k: V / (w0 * Math.exp(rho * S * u)) });
  }
  const b = (i) => { const wi = i ? w1 : w0; return (w1 * w1 - w0 * w0 + (i ? -1 : 1) * rho ** 4 * u1 * u1) / (2 * wi * rho * rho * u1); };
  const r = (i) => Math.log(-b(i) + Math.sqrt(b(i) ** 2 + 1));
  const r0 = r(0), S = (r(1) - r0) / rho;
  return u => {
    const s = S * u, w = w0 * Math.cosh(r0) / Math.cosh(rho * s + r0);
    const d = w0 / (rho * rho) * (Math.cosh(r0) * Math.tanh(rho * s + r0) - Math.sinh(r0));
    return { x: c0[0] + dx / u1 * d, y: c0[1] + dy / u1 * d, k: V / w };
  };
}
/** the loop: hold on the whole map, fly in, drift, fly out; frames as { x, y, k } (k: px per unit) */
function loopPath(whole, dest, V, fps) {
  const T = { hold: 0.8, in: 3.4, drift: 2.4, out: 3.4 };
  const driftBy = 0.16 * V / dest.k;                   // a sixth of the view, rightward and a little down
  const d1 = [dest.x + driftBy * 0.94, dest.y + driftBy * 0.34];
  const pin = zoomPan([whole.x, whole.y], whole.k, [dest.x, dest.y], dest.k, V);
  const pout = zoomPan(d1, dest.k, [whole.x, whole.y], whole.k, V);
  const frames = [];
  const n = s => Math.round(s * fps);
  for (let i = 0; i < n(T.hold); i++) frames.push({ ...whole, still: i > 0 });
  for (let i = 0; i < n(T.in); i++) frames.push(pin(ease(i / n(T.in))));
  for (let i = 0; i < n(T.drift); i++) { const u = ease(i / n(T.drift)); frames.push({ x: dest.x + (d1[0] - dest.x) * u, y: dest.y + (d1[1] - dest.y) * u, k: dest.k }); }
  for (let i = 0; i < n(T.out); i++) frames.push(pout(ease(i / n(T.out))));
  return frames;           // the next frame would be `whole` again: the loop closes on frame 0
}

// ---- settling: no request in flight and the viewer's own pending counters at zero, for three frames ---------------
function tracker(page) {
  const live = new Set();
  page.on('request', r => live.add(r));
  page.on('requestfinished', r => live.delete(r));
  page.on('requestfailed', r => live.delete(r));
  return () => live.size;
}
async function settle(page, inflight, check, ms = 20000) {
  const until = Date.now() + ms;
  let quiet = 0;
  while (quiet < 3) {
    if (Date.now() > until) return false;
    const ok = await page.evaluate(async (c) => { await new Promise(requestAnimationFrame); return c ? eval(c) : true; }, check);
    if (ok && inflight() === 0) quiet++; else quiet = 0;
  }
  return true;
}

// ---- one preview ---------------------------------------------------------------------------------------------------
async function capture(browser, name, P) {
  const dir = path.join(SCRATCH, name);
  rmSync(dir, { recursive: true, force: true }); mkdirSync(dir, { recursive: true });
  const W = P.width || P.size, H = P.height || P.size;
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1, colorScheme: 'dark', reducedMotion: 'no-preference' });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e).slice(0, 200)));
  const inflight = tracker(page);
  let set, check, frames;
  const t0 = Date.now();

  if (P.kind === 'hex') {
    await page.goto(`${CONF.bases.hex}#map=${P.map}&embed=1&mode=dark`, { waitUntil: 'load' });
    await page.waitForFunction(() => window.hexmap?.embed?.ready, null, { timeout: 120000 });
    await page.waitForFunction(() => window.hexmap.idle(), null, { timeout: 120000, polling: 200 });
    await page.waitForTimeout(1500);      // the boot note fades out
    const raw = await page.evaluate(() => window.hexmap.B.manifest.bounds);      // [xmin, ymin, xmax, ymax] once loaded
    const b = Array.isArray(raw) ? { xmin: raw[0], ymin: raw[1], xmax: raw[2], ymax: raw[3] } : raw;
    const k = 0.94 * Math.min(W / (b.xmax - b.xmin), H / (b.ymax - b.ymin));
    const whole = { x: (b.xmin + b.xmax) / 2, y: (b.ymin + b.ymax) / 2, k };
    frames = loopPath(whole, { x: P.dest.x, y: P.dest.y, k: P.dest.w / Math.sqrt(3) }, Math.min(W, H), FPS);
    set = f => page.evaluate(([x, y, w]) => window.postMessage({ source: 'hexmap-host', type: 'camera', x, y, w }, '*'), [f.x, f.y, f.k * Math.sqrt(3)]);
    check = 'window.hexmap.idle()';      // every layer drawn, nothing fading in, nothing pending (main.js)
  } else if (P.kind === 'grid') {
    await page.goto(`${CONF.bases.grid}#map=${P.map}&mode=dark`, { waitUntil: 'load' });
    await page.waitForFunction(() => window.shufflesnap?.state?.manifest, null, { timeout: 120000 });
    // the grid alone: hide the page's chrome and let the viewer re-measure
    await page.addStyleTag({ content: 'body > *:not(canvas):not(#stage):not(main) { display: none !important; } #top, #bar, .toast, #inspector { display: none !important; }' });
    await page.evaluate(() => window.dispatchEvent(new Event('resize')));
    await page.waitForTimeout(500);
    const g = await page.evaluate(() => ({ w: window.shufflesnap.state.manifest.gridW, h: window.shufflesnap.state.manifest.gridH, fit: window.shufflesnap.fit() }));
    const whole = { x: g.w / 2, y: g.h / 2, k: Math.max(W / g.w, H / g.h) };      // the whole grid edge to edge, no margin
    frames = loopPath(whole, { x: P.dest.cx, y: P.dest.cy, k: P.dest.tp }, Math.min(W, H), FPS);
    set = f => page.evaluate(([x, y, k]) => window.shufflesnap.setView(x, y, k), [f.x, f.y, f.k]);
    check = 'window.shufflesnap.stats().active === 0';
  } else if (P.kind === 'world') {
    await page.goto(`${CONF.bases.world}#world=${P.world}`, { waitUntil: 'load' });
    await page.waitForFunction('window.proto && document.getElementById("loading").classList.contains("gone")', null, { timeout: 120000 });
    await page.addStyleTag({ content: 'body > *:not(canvas#c) { display: none !important; }' });
    await page.evaluate(() => { const K = window.proto.knobs; K.set('ship', false); K.set('tags', false); K.set('hud', false); });
    const g = await page.evaluate(() => {
      // aim at the mean of the rooms; the radius reaches the farthest room's far side
      const it = window.proto.top.items, c = [0, 0, 0];
      for (const i of it) for (let a = 0; a < 3; a++) c[a] += i.position[a] / it.length;
      let R = 0; for (const i of it) R = Math.max(R, Math.hypot(...i.position.map((v, a) => v - c[a])) + (i.reach || 0));
      return { c, R };
    });
    const o = P.orbit, n = Math.round(o.seconds * FPS);
    frames = [];
    for (let i = 0; i < n; i++) {
      const th = o.sway * Math.sin(2 * Math.PI * i / n), e = o.elevation + 0.05 * Math.sin(4 * Math.PI * i / n), D = g.R * o.distance;
      frames.push({ pos: [g.c[0] + D * Math.sin(th) * Math.cos(e), g.c[1] + D * Math.sin(e), g.c[2] + D * Math.cos(th) * Math.cos(e)], at: g.c });
    }
    set = f => page.evaluate(([p, a]) => window.proto.lookFrom(p, a), [f.pos, f.at]);
    check = null;
  }

  let unsettled = 0;
  for (let i = 0; i < frames.length; i++) {
    const file = path.join(dir, `f${String(i).padStart(4, '0')}.jpg`);
    if (frames[i].still && i > 0) { copyFileSync(path.join(dir, `f${String(i - 1).padStart(4, '0')}.jpg`), file); continue; }
    await set(frames[i]);
    if (!(await settle(page, inflight, check))) unsettled++;
    await page.screenshot({ path: file, type: 'jpeg', quality: 94 });
    if (i % 60 === 0) process.stdout.write(`  ${name} ${i}/${frames.length}\n`);
  }
  await page.close();

  // encode: H.264 for every browser (Safari included); a 3D sway gets a key frame every 6 frames so the page can scrub it
  const ff = ffmpegPath();
  mkdirSync(OUT, { recursive: true });
  const mp4 = path.join(OUT, `${name}.mp4`), poster = path.join(OUT, `${name}.webp`);
  const gop = P.kind === 'world' ? 6 : FPS * 2;
  const enc = spawnSync(ff, ['-y', '-loglevel', 'error', '-framerate', String(FPS), '-i', path.join(dir, 'f%04d.jpg'),
    '-c:v', 'libx264', '-preset', 'slow', '-crf', String(P.crf ?? CRF), '-g', String(gop), '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', mp4], { encoding: 'utf8' });
  if (enc.status) throw new Error(enc.stderr);
  const pst = spawnSync(ff, ['-y', '-loglevel', 'error', '-i', path.join(dir, 'f0000.jpg'), '-c:v', 'libwebp', '-quality', '82', poster], { encoding: 'utf8' });
  if (pst.status) throw new Error(pst.stderr);
  if (!KEEP) rmSync(dir, { recursive: true, force: true });
  const kb = f => Math.round(statSync(f).size / 1024);
  console.log(JSON.stringify({ name, frames: frames.length, seconds: +(frames.length / FPS).toFixed(1), mp4KB: kb(mp4), posterKB: kb(poster), unsettled, minutes: +((Date.now() - t0) / 60000).toFixed(1), errors: errors.slice(0, 3) }));
}

const browser = await pw.chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] });
try { for (const n of todo) await capture(browser, n, CONF.previews[n]); } finally { await browser.close(); }
