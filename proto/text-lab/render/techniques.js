/** techniques: the same strings drawn by each technique at controlled sizes and turns.
 *  World units are CSS pixels at the middle of the surface (the camera distance is set from the panel's height), so a
 *  row asked for at a capital height of 8 is 8 pixels tall where the surface crosses the middle of the panel.
 *  window.lab is what tools/ocr-run.mjs drives: lab.set({ tilt, axis, ground, set }), lab.rows() -> where every row is. */
import * as THREE from 'three';
import { $, kb, createState, createGallery, pagesNav } from './common.js';
import { loadFontAtlas, createTextBatch, shape, measure, place, plateOf } from './lib/index.js';

$('nav').innerHTML = pagesNav('techniques.html');
const SIZES = [24, 16, 12, 10, 8, 6], PW = 600, PH = 264, FOV = 10;
const FACES = [['inter-regular', 'Inter Regular'], ['inter-semibold', 'Inter SemiBold'], ['plexcond-regular', 'IBM Plex Sans Condensed Regular'], ['plexcond-semibold', 'IBM Plex Sans Condensed SemiBold'],
  ['overpass-regular', 'Overpass Regular'], ['overpass-semibold', 'Overpass SemiBold'], ['atkinson-regular', 'Atkinson Hyperlegible Next Regular'], ['atkinson-medium', 'Atkinson Hyperlegible Next Medium']];
const UNICODE = 'Über β-carotene: naïve Σ ≤ ∂x → 37 °C (Erdős–Rényi), Ω ≈ 4π·10⁻⁷';
const INK = { dark: '#f4ead8', light: '#1a1612', busy: '#fff6e2' }, GROUND = { dark: '#10151f', light: '#efe8d8', busy: '#777777' };

// kind: 'field' (atlas key suffix, antialiasing mode, taps, single channel?, mipmaps?) or 'canvas' (type size in px or 0 = exact, mipmaps, anisotropy)
const TECH = [
  { id: 'canvas-exact', kind: 'canvas', px: 0, mip: false, an: 1, why: 'canvas texture', name: 'Canvas text, redrawn at the exact size', say: 'The browser’s own text drawn into a texture at exactly the size asked for. The best a texture can be when it faces you; every change of size needs a redraw.' },
  { id: 'canvas-44', kind: 'canvas', px: 44, mip: false, an: 1, why: 'canvas texture', name: 'Canvas text, one 44 px drawing, no mipmaps', say: 'One drawing at 44 px type, shrunk by the sampler alone. Small sizes skip pixels and break up.' },
  { id: 'canvas-44-mip', kind: 'canvas', px: 44, mip: true, an: 8, why: 'canvas texture · today’s signs', name: 'Canvas text, 44 px, mipmaps, anisotropic 8', say: 'What signposts.js does today. Smooth and as readable as the fields at small sizes; the cost is memory per string.' },
  { id: 'canvas-88-mip', kind: 'canvas', px: 88, mip: true, an: 16, why: 'canvas texture · supersampled', name: 'Canvas text, 88 px, mipmaps, anisotropic 16', say: 'Twice the drawing, four times the bytes. Sharper close up, the same softness when small.' },
  { id: 'sdf-1', kind: 'field', aa: 1, taps: 1, channel: 1, why: 'single-channel field', name: 'Single-channel distance field, one tap', say: 'One distance per texel (what a run-time generator such as troika makes), with the usual one-number edge width.' },
  { id: 'msdf-fixed', kind: 'field', aa: 0, taps: 1, why: 'multi-channel field', name: 'Multi-channel field, fixed edge softness', say: 'The common mistake: a constant soft band. Right at one size, blurred when large, broken when small.' },
  { id: 'msdf-uniform', kind: 'field', aa: 1, taps: 1, why: 'multi-channel field', name: 'Multi-channel field, msdfgen’s edge rule, one tap', say: 'The edge is one pixel wide, from one number per pixel. Good face-on; thin strokes drop out when small and turned.' },
  { id: 'msdf-slanted', kind: 'field', aa: 2, taps: 1, why: 'multi-channel field', name: 'Multi-channel field, slanted edge rule, one tap', say: 'The edge width follows the direction the edge runs on screen. Crisper uprights on turned text, but with one tap it aliases and reads worse.' },
  { id: 'msdf-uniform-4', kind: 'field', aa: 1, taps: 4, why: 'multi-channel field · recommended', name: 'Multi-channel field, msdfgen’s edge rule, 4 taps', say: 'Four taps inside each pixel: small and turned text stops losing thin strokes. This is the recommended setting and the default of the library.' },
  { id: 'msdf-slanted-4', kind: 'field', aa: 2, taps: 4, why: 'multi-channel field', name: 'Multi-channel field, slanted edges, 4 taps', say: 'The slanted rule with four taps. Measured, it reads the same as the plain rule with four taps, so the extra arithmetic buys nothing.' },
  { id: 'msdf-mip', kind: 'field', aa: 1, taps: 1, mip: true, why: 'multi-channel field', name: 'Multi-channel field with a mipmapped atlas', say: 'Mipmaps average the three channels separately, which is no longer a field: small text fills in or fades.' },
  { id: 'msdf-24', kind: 'field', aa: 2, taps: 4, atlas: '-24', why: 'smaller atlas', name: 'Multi-channel field, 24 px per em atlas, 4 taps', say: 'An atlas with 2.3 times fewer bytes. As readable as the 40 px atlas at these sizes; corners round when the text is large.' },
  { id: 'msdf-64-16', kind: 'field', aa: 2, taps: 16, atlas: '-64', why: 'reference', name: 'Multi-channel field, 64 px per em atlas, 16 taps', say: 'The reference: a bigger atlas and sixteen taps a pixel.' },
];

let titles = [];
const gallery = createGallery(), fonts = new Map(), bytes = {};
const fontOf = async (key, mip = false) => { const k = key + (mip ? '+mip' : ''); if (!fonts.has(k)) fonts.set(k, loadFontAtlas(`./atlas/${key}.json`, { mipmaps: mip })); return fonts.get(k); };
const cssFace = async key => { const fam = 'lab-' + key; if (![...document.fonts].some(f => f.family === fam)) { const f = new FontFace(fam, `url(./fonts/${key}.ttf)`); await f.load(); document.fonts.add(f); } return fam; };
const busy = (() => { const c = document.createElement('canvas'); c.width = c.height = 256; const x = c.getContext('2d'); let s = 12345; const r = () => ((s = (s * 1103515245 + 12345) >>> 0) / 4294967296);
  for (let j = 0; j < 16; j++) for (let i = 0; i < 16; i++) { const v = Math.floor(r() * 255); x.fillStyle = `rgb(${v},${Math.floor(v * (.7 + .3 * r()))},${Math.floor(v * (.5 + .5 * r()))})`; x.fillRect(i * 16, j * 16, 16, 16); }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(PW / 128, PH / 128); return t; })();

const S = createState({ tilt: 0, axis: 'turn', ground: 'dark', face: 'inter-regular', set: 0, halo: 0, plate: 0, weight: 0, gamma: 1 }, () => rebuild());
const k1 = $('knobs'), k2 = $('knobs2');
S.pills(k1, 'turned away', 'tilt', [[0, '0°'], [30, '30°'], [60, '60°'], [75, '75°']]);
S.pills(k1, 'about', 'axis', [['turn', 'the upright (a wall you pass)'], ['lean', 'the level (a floor ahead)']]);
S.pills(k1, 'ground', 'ground', [['dark', 'dark'], ['light', 'light'], ['busy', 'pictures']]);
S.select(k1, 'typeface', 'face', FACES);
S.pills(k2, 'titles', 'set', [[0, 'A'], [1, 'B'], [2, 'C']]);
S.pills(k2, 'halo', 'halo', [[0, 'off'], [1, 'on']], 'A dark (or light) outline grown from the true distance channel');
S.pills(k2, 'plate', 'plate', [[0, 'off'], [1, 'on']], 'A backing plate behind each row');
S.slider(k2, 'weight', 'weight', -0.03, 0.04, 0.005, v => (v > 0 ? '+' : '') + v.toFixed(3), 'Moves the outline out (+) or in (-), in ems. Light text on dark wants a little more.');
S.slider(k2, 'gamma', 'gamma', 1, 2.2, 0.1, v => v.toFixed(1), 'coverage^(1/gamma): gives back the weight that blending in sRGB takes from light text on dark');

/** the rows of this setting: [{ cap, text, y }] with text cut to fit the surface at that size */
function rowsFor(font) {
  const pool = titles, rows = []; let y = PH / 2 - 14;
  [...SIZES, 12].forEach((cap, r) => {
    const em = cap / font.capHeight, last = r === SIZES.length; y -= cap;
    let text = last ? UNICODE : pool[(S.K.set * 6 + r) * 5 % pool.length];
    const words = text.split(' '); let cut = words.length; while (cut > 1 && measure(font, words.slice(0, cut).join(' ')) * em > PW - 24) cut--;
    rows.push({ cap, em, text: words.slice(0, cut).join(' ').replace(/[,:;(]$/, ''), y, ocr: !last }); y -= 10 + cap * 0.55;
  });
  return rows;
}

const tiles = [];
async function rebuild() {
  const K = S.K, tok = ++rebuild.tok, ink = INK[K.ground], other = K.ground === 'light' ? '#f4ead8' : '#0b0e14';
  const base = await fontOf(K.face), fam = await cssFace(K.face); if (tok !== rebuild.tok) return;
  const rows = rowsFor(base);
  for (const t of tiles) {
    const T = t.tech;
    t.view.classList.toggle('light', K.ground === 'light');
    t.plane.material.color.set(GROUND[K.ground]); t.plane.material.map = K.ground === 'busy' ? busy : null; t.plane.material.needsUpdate = true;
    t.group.rotation.set(K.axis === 'lean' ? -THREE.MathUtils.degToRad(K.tilt) : 0, K.axis === 'turn' ? THREE.MathUtils.degToRad(K.tilt) : 0, 0);
    if (t.text) { t.group.remove(t.text); t.dispose?.(); t.text = null; }
    if (T.kind === 'field') {
      const key = T.atlas ? 'inter-regular' + T.atlas : K.face, font = await fontOf(key, !!T.mip); if (tok !== rebuild.tok) return;
      const batch = createTextBatch(font, { glyphs: 1024, strings: 8, depthTest: false });
      const u = batch.material.uniforms; u.uAA.value = T.aa; u.uTaps.value = T.taps; u.uChannel.value = T.channel || 0; u.uGamma.value = K.gamma;
      for (const r of rows) { const g = place(font, [{ text: r.text }], { align: 'left' }), w = g.width;
        batch.add({ glyphs: g, origin: [-PW / 2 + 12 + w * r.em / 2, r.y + r.cap / 2, 0.5], size: r.em, color: ink, weight: K.weight, halo: K.halo ? 0.085 : 0, haloColor: other, plate: K.plate ? plateOf(g.bounds, 0.4, 0.3) : null, plateColor: other, plateOpacity: 0.82 }); }
      batch.commit(); t.text = batch.object; t.batch = batch; t.dispose = () => batch.dispose(); t.group.add(t.text);
      bytes[T.id] = { png: font.pngBytes, gpu: font.w * font.h * (T.channel ? 1 : 4) * (T.mip ? 4 / 3 : 1), glyphs: batch.stats.glyphs, glyphBytes: batch.stats.glyphBytes, atlas: `${font.w}×${font.h}` };
    } else {
      // every row drawn into one canvas, either at its own exact size or all at T.px type
      const dpr = gallery.renderer.getPixelRatio(), ems = rows.map(r => (T.px ? T.px : r.em * dpr)), pad = 6;
      const cv = document.createElement('canvas'), cx = cv.getContext('2d'); let W = 0, H = 0; const at = [];
      rows.forEach((r, i) => { cx.font = `${ems[i]}px "${fam}"`; const w = Math.ceil(cx.measureText(r.text).width) + pad * 2 + ems[i], h = Math.ceil(ems[i] * 1.5) + pad * 2; at.push({ y: H, w, h }); W = Math.max(W, w); H += h; });
      cv.width = Math.min(8192, W); cv.height = H; cx.textBaseline = 'alphabetic';
      const grp = new THREE.Group(), map = new THREE.CanvasTexture(cv); map.colorSpace = THREE.SRGBColorSpace; map.generateMipmaps = T.mip; map.minFilter = T.mip ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter; map.anisotropy = T.an;
      rows.forEach((r, i) => { const e = ems[i], a = at[i], bx = pad + e * 0.5, by = a.y + pad + e * 1.05; cx.font = `${e}px "${fam}"`;
        if (K.plate) { cx.fillStyle = other + 'd1'; cx.beginPath(); cx.roundRect(bx - e * 0.4, by - e * (base.capHeight + 0.3), a.w - e - pad * 2 + e * 0.8, e * (base.capHeight + 0.6), e * 0.18); cx.fill(); }
        if (K.halo) { cx.strokeStyle = other; cx.lineWidth = e * 0.17; cx.lineJoin = 'round'; cx.strokeText(r.text, bx, by); }
        if (K.weight > 0) { cx.strokeStyle = ink; cx.lineWidth = e * K.weight * 2; cx.lineJoin = 'round'; cx.strokeText(r.text, bx, by); }
        cx.fillStyle = ink; cx.fillText(r.text, bx, by);
        const s = r.em / e, geo = new THREE.PlaneGeometry(a.w * s, a.h * s), uv = geo.attributes.uv;
        for (let k = 0; k < 4; k++) uv.setXY(k, uv.getX(k) * a.w / cv.width, 1 - (a.y + (1 - uv.getY(k)) * a.h) / cv.height);
        const m = new THREE.Mesh(geo, t.canvasMat); m.position.set(-PW / 2 + 12 + (a.w / 2 - bx) * s, r.y + ((by - a.y) - a.h / 2) * s, 0.5); grp.add(m); });
      map.needsUpdate = true; t.canvasMat.map = map; t.canvasMat.needsUpdate = true;
      t.text = grp; t.dispose = () => { map.dispose(); grp.children.forEach(m => m.geometry.dispose()); }; t.group.add(grp);
      bytes[T.id] = { gpu: cv.width * cv.height * 4 * (T.mip ? 4 / 3 : 1), strings: rows.length, atlas: `${cv.width}×${cv.height}` };
    }
    t.rows = rows;
  }
  gallery.invalidate(); feet(); lab.ready = true; lab.version = tok;
}
rebuild.tok = 0;
const cost = {};
function feet() {
  for (const t of tiles) { const b = bytes[t.tech.id]; if (!b) continue; const ms = cost[t.tech.id];
    const mem = t.tech.kind === 'field' ? `atlas ${b.atlas}, ${kb(b.png || 0)} to download, ${kb(b.gpu)} in memory for every string; ${b.glyphBytes / b.glyphs} bytes a glyph on top`
      : `texture ${b.atlas} = ${kb(b.gpu)} in memory for these ${b.strings} strings (${kb(b.gpu / b.strings)} each)`;
    t.foot.innerHTML = `${t.tech.say}<br><b>${ms ? ms.toFixed(1) + ' ms a draw here' : '… ms'}</b> · ${mem}`; }
}
function measureCost() { for (const t of tiles) cost[t.tech.id] = gallery.timeTile(t, 10); feet(); return cost; }

const lab = window.lab = { ready: false, K: S.K, gallery, tiles, cost, bytes, measureCost,
  set(o) { lab.ready = false; return S.set(o); },
  /** for each panel: its id, the view's rectangle on the page, and for each row its text, cap height and the four corners
   *  (top-left, top-right, bottom-right, bottom-left; pixels in the view) of the box the row's text occupies */
  rows() { return tiles.map(t => { const r = t.view.getBoundingClientRect(); t.camera.aspect = r.width / r.height; t.before(r); t.camera.updateProjectionMatrix(); t.scene.updateMatrixWorld(true); t.camera.updateMatrixWorld(true);
    const P = (x, y) => { const v = new THREE.Vector3(x, y, 0.5).applyMatrix4(t.group.matrixWorld).project(t.camera); return [(v.x + 1) / 2 * r.width, (1 - v.y) / 2 * r.height]; };
    return { id: t.tech.id, name: t.tech.name, rect: [r.left + scrollX, r.top + scrollY, r.width, r.height],
      rows: t.rows.map(w => { const x0 = -PW / 2 + 6, x1 = PW / 2 - 6, y0 = w.y - w.cap * 0.42, y1 = w.y + w.cap * 1.42; return { cap: w.cap, text: w.text, ocr: w.ocr, quad: [P(x0, y1), P(x1, y1), P(x1, y0), P(x0, y0)] }; }) }; }); } };

(async () => {
  const cells = await fetch('./data/cells.json').then(r => r.json());
  titles = cells.openalex.cells.flatMap(c => c.titles).filter(t => /^[A-Za-z0-9 ,:\-]+$/.test(t) && t.length > 70 && t.length < 140);
  for (const T of TECH) {
    const t = gallery.addTile({ why: T.why, name: T.name, foot: T.say, viewClass: 'fixed', fov: FOV }); t.tech = T;
    t.group = new THREE.Group(); t.scene.add(t.group);
    t.plane = new THREE.Mesh(new THREE.PlaneGeometry(PW, PH), new THREE.MeshBasicMaterial({ color: GROUND.dark })); t.group.add(t.plane);
    t.canvasMat = new THREE.MeshBasicMaterial({ transparent: true, depthTest: false });
    t.before = r => { t.camera.fov = FOV; t.camera.position.set(0, 0, r.height / 2 / Math.tan(THREE.MathUtils.degToRad(FOV / 2))); t.camera.near = 50; t.camera.far = 9000; t.batch?.view(t.camera, r.height); };
    tiles.push(t);
  }
  $('loading').remove();
  await rebuild();
  S.sync();
  $('caption').textContent = 'Sizes are capital heights in CSS pixels at the middle of the surface. Timings are from this browser; in the screenshots of this study that is software rendering on a CPU, so read them as relative.';
  requestAnimationFrame(() => setTimeout(() => { measureCost(); lab.measured = true; }, 50));
  fetch('./data/ocr-summary.json').then(r => (r.ok ? r.json() : null)).then(j => { if (j) import('./ocr-table.js').then(m => m.render(j, $('ocr'))); }).catch(() => {});
})();
