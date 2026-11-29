/** signs: naming a cluster from OUTSIDE, on real cuboid shells (British Library Voronoi world, used as geometry) with
 *  real OpenAlex container names. Eight treatments; either one treatment on eight shells or all eight on one shell.
 *  window.lab.set({ ... }) drives it for screenshots. */
import * as THREE from 'three';
import { $, fmt, createState, createGallery, pagesNav } from './common.js';
import { loadFontAtlas, createTextBatch, layoutInBox, layoutText, place, plateOf, applyCase, measure,
  solidFromCells, closeShape, shellGeometry, faceRects, girthLoop, bandPlate, layoutBand } from './lib/index.js';

$('nav').innerHTML = pagesNav('signs.html');
const FACES = [['plexcond', 'IBM Plex Sans Condensed'], ['inter', 'Inter'], ['overpass', 'Overpass'], ['atkinson', 'Atkinson Hyperlegible Next']];
const HEAVY = { plexcond: 'semibold', inter: 'semibold', overpass: 'semibold', atkinson: 'medium' };
const VARIANTS = [
  ['above', 'Sign above, facing you', 'Today’s treatment: a plate on a post that turns to face the camera. Always face-on, so it reads at the smallest size, but it floats free of the shape and signs of neighbours overlap.'],
  ['face', 'Name on a face', 'The name fitted to the largest flat rectangle of each side, on a dark plate. Reads when that side faces you; goes with the shape.'],
  ['belt', 'Band, a square belt', 'A band around the girth, drawn as the bounding rectangle of the shell at that height: four long straight runs, the name repeated around.'],
  ['sides', 'Band, the whole name on every side', 'The same belt, but each side carries the whole name, wrapped onto two lines if it must. From any one place you see one or two sides, so you always see the whole name.'],
  ['hug', 'Band, hugging the shape', 'The same band following every step of the shell. Closer to the shape, but the runs are shorter, so long names break across corners.'],
  ['medallion', 'Band with an icon medallion', 'The belt with a round badge on each side carrying the cluster’s icon. The badge is what you see from far; the band is what you read near.'],
  ['banner', 'Vertical banner', 'The name turned on its side on a banner beside the shape. Fits tall thin shapes; reading sideways is slower.'],
  ['emboss', 'Lettered large across each side', 'The name as large as the side’s outline allows, in a tint of the shell’s own colour with no plate, standing on the outermost squares. Large and quiet; parts of it float where the shape steps back.'],
];
const PALETTE = ['#6f8fb8', '#b88a5a', '#7fa890', '#a57fa6'], INKC = '#f6ecd6', PLATE = '#0d1118';
const gallery = createGallery(), fonts = new Map();
const fontOf = key => { if (!fonts.has(key)) fonts.set(key, loadFontAtlas(`./atlas/${key}.json`)); return fonts.get(key); };

const S = createState({ compare: 'treatments', variant: 'belt', shell: 3, dist: 3, face: 'plexcond', weight: 'heavy', caseOf: 'upper', track: 0.03, band: 0.2, len: 'median', spin: 0.55 }, () => rebuild());
const k1 = $('knobs'), k2 = $('knobs2');
S.pills(k1, 'compare', 'compare', [['treatments', 'eight treatments, one shell'], ['shells', 'one treatment, eight shells']]);
S.select(k1, 'treatment', 'variant', VARIANTS.map(v => [v[0], v[1]]));
S.pills(k1, 'shell', 'shell', [0, 1, 2, 3, 4, 5, 6, 7].map(i => [i, String(i + 1)]));
S.slider(k1, 'distance', 'dist', 1.6, 30, 0.1, v => v.toFixed(1) + '×', 'Camera distance, in shell radii');
S.select(k2, 'typeface', 'face', FACES);
S.pills(k2, 'weight', 'weight', [['regular', 'regular'], ['heavy', 'semibold']]);
S.pills(k2, 'case', 'caseOf', [['asis', 'As Written'], ['upper', 'CAPITALS']]);
S.slider(k2, 'letter-spacing', 'track', -0.02, 0.14, 0.01, v => v.toFixed(2), 'Added to every letter, in ems');
S.slider(k2, 'band height', 'band', 0.06, 0.4, 0.02, v => Math.round(v * 100) + '%', 'Height of the band as a share of the shell’s height; the capitals are half of it');
S.pills(k2, 'name', 'len', [['short', 'short'], ['median', 'median'], ['long', 'long']], 'Real OpenAlex container signs, by length');

let shells, names, iconFont;
const shellMat = color => new THREE.ShaderMaterial({ uniforms: { uColor: { value: new THREE.Color(color) } },
  vertexShader: `varying vec2 vUv; varying vec3 vN; void main(){ vUv = uv; vN = normalMatrix * normal; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
  fragmentShader: `uniform vec3 uColor; varying vec2 vUv; varying vec3 vN;
    void main(){ vec2 e = min(vUv, 1. - vUv); float line = 1. - smoothstep(.015, .05, min(e.x, e.y));
      float l = .5 + .5 * max(dot(normalize(vN), normalize(vec3(-.35, .8, .5))), 0.);
      gl_FragColor = vec4(mix(uColor * l, uColor * l * 1.5 + .04, line * .55), 1.);
      #include <colorspace_fragment>
    }` });
const plain = (color, opacity = 1) => new THREE.MeshBasicMaterial({ color, transparent: opacity < 1, opacity, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 });

function pickNames(len) {
  const l1 = names.l1.map(n => n.sign), by = l1.slice().sort((a, b) => a.length - b.length || a.localeCompare(b)), uniq = [...new Set(by)];
  const want = len === 'short' ? uniq.filter(s => s.length <= 18) : len === 'long' ? uniq.filter(s => s.length >= 58) : uniq.filter(s => s.length >= 26 && s.length <= 40);
  return Array.from({ length: 8 }, (_, i) => want[Math.floor((i + 0.5) * want.length / 8)]);
}

function build(t, variant, shellIndex, rawName, font, K) {
  for (const o of t.made) { t.root.remove(o); o.traverse?.(m => { m.geometry?.dispose?.(); }); } t.made = []; t.batch?.dispose(); t.icons?.dispose();
  const sh = shells[shellIndex], shape = closeShape(solidFromCells(sh.shell.cells, sh.shell.G, 3)), G = shape.G;
  let lo = [G, G, G], hi = [0, 0, 0]; for (let z = 0; z < G; z++) for (let y = 0; y < G; y++) for (let x = 0; x < G; x++) if (shape.at(x, y, z)) { lo = [Math.min(lo[0], x), Math.min(lo[1], y), Math.min(lo[2], z)]; hi = [Math.max(hi[0], x + 1), Math.max(hi[1], y + 1), Math.max(hi[2], z + 1)]; }
  const c = lo.map((v, a) => (v + hi[a]) / 2), ext = hi.map((v, a) => v - lo[a]); t.radius = Math.hypot(...ext) / 2; t.root.position.set(-c[0], -c[1], -c[2]);
  const color = PALETTE[shellIndex % PALETTE.length], add = o => { t.root.add(o); t.made.push(o); return o; };
  add(new THREE.Mesh(shellGeometry(shape).geometry, shellMat(color)));
  const batch = t.batch = createTextBatch(font, { glyphs: 4096, strings: 64 }), icons = t.icons = createTextBatch(iconFont, { glyphs: 64, strings: 64 });
  const name = applyCase(rawName, K.caseOf === 'upper' ? 'upper' : 'asis'), o = { tracking: K.track }, info = { variant, chars: [...name].length, shown: [...name].length, lines: 1, repeats: 1, capWorld: 0 };
  const icon = iconFont.glyphs.get([...iconFont.glyphs.keys()][(shellIndex * 7 + 3) % iconFont.count]);
  const iconAt = (origin, right, up, size, mode = 'fixed') => icons.add({ glyphs: { n: 1, x: [-(icon.l + icon.r) / 2], y: [-(icon.b + icon.t) / 2], id: [icon.i] }, origin, right, up, size, mode, color: '#f6c98b' });
  // the girth: the height where the shell is widest
  let yBest = Math.floor(c[1]), aBest = -1; for (let y = lo[1]; y < hi[1]; y++) { let a = 0; for (let z = 0; z < G; z++) for (let x = 0; x < G; x++) a += shape.at(x, y, z); if (a > aBest * 1.08) { aBest = a; yBest = y; } }
  const h = Math.max(0.5, K.band * ext[1]), y0 = Math.max(lo[1], Math.min(hi[1] - h, yBest + 0.5 - h / 2)), y1 = y0 + h;

  if (variant === 'above') {
    const W = Math.max(ext[0], ext[2]) * 1.1, lay = layoutInBox(font, name, { width: W, height: W * 0.2, maxLines: 2, ...o }), top = [c[0], hi[1] + lay.size * (0.9 + lay.lines.length * 0.6), c[2]]; t.lookY = (top[1] - hi[1]) * 0.95;
    batch.add({ glyphs: lay, origin: top, right: [1, 0, 0], up: [0, 1, 0], mode: 'billboard', size: lay.size, color: INKC, plate: plateOf(lay.bounds, 0.6, 0.5), plateColor: PLATE, plateOpacity: 0.92 });
    const post = add(new THREE.Mesh(new THREE.BoxGeometry(0.12, top[1] - hi[1], 0.12), plain('#b9ab92'))); post.position.set(c[0], (top[1] + hi[1]) / 2 - lay.size * 0.6, c[2]);
    Object.assign(info, { shown: lay.shown, lines: lay.lines.length, capWorld: lay.size * font.capHeight, trunc: lay.truncated });
  } else if (variant === 'face' || variant === 'emboss') {
    const dirs = [0, 1, 4, 5], rects = faceRects(shape, { dirs, aspect: variant === 'emboss' ? 2.5 : 4, project: variant === 'emboss' }); let first = true;
    for (const d of dirs) { const r = rects.find(q => q.d === d); if (!r || r.w < 2) continue;
      const lay = layoutInBox(font, name, { width: r.w - 0.7, height: r.h - (variant === 'emboss' ? 0.3 : 0.6), maxLines: variant === 'emboss' ? 4 : 3, ...o }), at = r.centre.map((v, a) => v + r.normal[a] * 0.04);
      if (variant === 'emboss') batch.add({ glyphs: lay, origin: at, right: r.right, up: r.up, size: lay.size, color: new THREE.Color(color).lerp(new THREE.Color('#ffffff'), 0.72).getStyle(), halo: 0.05, haloColor: new THREE.Color(color).multiplyScalar(0.35).getStyle(), weight: 0.01 });
      else batch.add({ glyphs: lay, origin: at, right: r.right, up: r.up, size: lay.size, color: INKC, plate: plateOf(lay.bounds, 0.5, 0.42), plateColor: PLATE, plateOpacity: 0.9 });
      if (first || lay.size * font.capHeight > info.capWorld) { Object.assign(info, { shown: lay.shown, lines: lay.lines.length, capWorld: lay.size * font.capHeight, trunc: lay.truncated, rect: `${r.w}×${r.h}` }); first = false; } }
  } else if (variant === 'sides') {
    const loop = girthLoop(shape, Math.floor(y0), Math.ceil(y1), { mode: 'belt' }); let first = true;
    add(new THREE.Mesh(bandPlate(loop, { y0, y1, lift: 0.05 }), plain(PLATE, 0.94)));
    for (const edge of [y0 + h * 0.05, y1 - h * 0.05]) add(new THREE.Mesh(bandPlate(loop, { y0: edge - h * 0.02, y1: edge + h * 0.02, lift: 0.07 }), plain('#f6c98b')));
    for (const r of loop) { if (r.length < 2) continue; const lay = layoutInBox(font, name, { width: r.length * 0.92, height: h * 0.74, maxLines: 2, lineHeight: 1.12, ...o });
      batch.add({ glyphs: lay, origin: [(r.a[0] + r.b[0]) / 2 + r.normal[0] * 0.09, (y0 + y1) / 2, (r.a[1] + r.b[1]) / 2 + r.normal[2] * 0.09], right: r.right, up: [0, 1, 0], size: lay.size, color: INKC });
      if (first || lay.size * font.capHeight > info.capWorld) { Object.assign(info, { shown: lay.shown, lines: lay.lines.length, capWorld: lay.size * font.capHeight, trunc: lay.truncated, rect: `${Math.round(r.length)}×${h.toFixed(1)}` }); first = false; } }
  } else if (variant === 'belt' || variant === 'hug' || variant === 'medallion') {
    const loop = girthLoop(shape, Math.floor(y0), Math.ceil(y1), { mode: variant === 'hug' ? 'hug' : 'belt', close: 3 }), size = h * 0.5 / font.capHeight;
    const strip = add(new THREE.Mesh(bandPlate(loop, { y0, y1, lift: 0.05 }), plain(PLATE, 0.94)));
    for (const edge of [y0 + h * 0.06, y1 - h * 0.06]) add(new THREE.Mesh(bandPlate(loop, { y0: edge - h * 0.025, y1: edge + h * 0.025, lift: 0.07 }), plain('#f6c98b')));
    const R = h * 0.95, badge = variant === 'medallion';
    const band = layoutBand(font, name, badge ? loop.map(r => ({ ...r, a: [r.a[0] + r.right[0] * R * 2.1, r.a[1] + r.right[2] * R * 2.1], length: Math.max(0.01, r.length - R * 2.1) })) : loop, { size, y: (y0 + y1) / 2, lift: 0.09, sep: '   ◆   ', minRun: 2.5, ...o });
    for (const s of band.strings) batch.add({ ...s, color: INKC });
    const perRun = Math.floor((loop[0].length / band.size - 1) / (measure(font, 'ENERGY', o) / 6));
    if (badge) for (const r of loop) { if (r.length < R * 2.4) continue; const p = [r.a[0] + r.right[0] * R * 1.05 + r.normal[0] * 0.16, (y0 + y1) / 2, r.a[1] + r.right[2] * R * 1.05 + r.normal[2] * 0.16];
      const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), new THREE.Vector3(...r.normal));
      const disc = add(new THREE.Mesh(new THREE.CircleGeometry(R, 40), plain(PLATE))), ring = add(new THREE.Mesh(new THREE.RingGeometry(R * 0.9, R, 40), plain('#f6c98b')));
      for (const m of [disc, ring]) { m.position.set(...p); m.quaternion.copy(q); } ring.position.add(new THREE.Vector3(...r.normal).multiplyScalar(0.02));
      iconAt(p.map((v, a) => v + r.normal[a] * 0.05), r.right, [0, 1, 0], R * 1.25); }
    void strip; Object.assign(info, { perRun, repeats: band.repeats, capWorld: band.size * font.capHeight, runs: loop.length, used: band.used, longest: Math.round(loop[0].length) });
  } else if (variant === 'banner') {
    const H = ext[1] * 1.1, lay = layoutInBox(font, name, { width: H, height: H * 0.11, maxLines: 1, ...o });
    batch.add({ glyphs: lay, origin: [c[0], c[1], c[2]], right: [0, 1, 0], up: [-1, 0, 0], mode: 'billboard', size: lay.size, color: INKC, plate: plateOf(lay.bounds, 0.6, 0.5), plateColor: PLATE, plateOpacity: 0.92 });
    t.bannerShift = t.radius * 0.68; t.bannerId = 0;
    Object.assign(info, { shown: lay.shown, lines: lay.lines.length, capWorld: lay.size * font.capHeight, trunc: lay.truncated });
  }
  batch.commit(); icons.commit(); add(batch.object); add(icons.object);
  t.info = info; t.c = c; t.variant = variant;
}

const tiles = [];
async function rebuild() {
  const K = S.K, tok = ++rebuild.tok, font = await fontOf(`${K.face}-${K.weight === 'heavy' ? HEAVY[K.face] : 'regular'}`); if (tok !== rebuild.tok) return;
  const picked = pickNames(K.len);
  tiles.forEach((t, i) => {
    const variant = K.compare === 'treatments' ? VARIANTS[i][0] : K.variant, shell = K.compare === 'treatments' ? K.shell : i, name = K.compare === 'treatments' ? picked[K.shell] : picked[i], V = VARIANTS.find(v => v[0] === variant);
    build(t, variant, shell, name, font, K); t.rawName = name; t.font = font;
    t.whyEl.textContent = K.compare === 'treatments' ? V[1] : `shell ${i + 1} · ${shells[shell].leaves} leaves`; t.nameEl.textContent = name; t.say = V[2];
  });
  gallery.invalidate(); lab.ready = true;
}
rebuild.tok = 0;

const lab = window.lab = { ready: false, K: S.K, tiles, gallery, set(o) { lab.ready = false; return S.set(o); } };
(async () => {
  [shells, names, iconFont] = await Promise.all([fetch('./data/shells.json').then(r => r.json()).then(j => j.shells), fetch('./data/names.json').then(r => r.json()), loadFontAtlas('./atlas/icons-placeholder.json')]);
  for (let i = 0; i < 8; i++) {
    const t = gallery.addTile({ viewClass: 'tall', fov: 30 }); t.orbit = true; t.theta = S.K.spin; t.phi = 0.22; t.made = []; t.root = new THREE.Group(); t.scene.add(t.root);
    t.before = (r, dpr) => { if (!t.batch) return; const d = t.radius * S.K.dist / Math.min(1, r.width / r.height);
      t.camera.position.set(Math.sin(t.theta) * Math.cos(t.phi), Math.sin(t.phi), Math.cos(t.theta) * Math.cos(t.phi)).multiplyScalar(d); t.camera.near = d * 0.02; t.camera.far = d * 6 + 100; t.camera.lookAt(0, t.variant === 'above' ? t.lookY : 0, 0);
      if (t.variant === 'banner') { t.camera.updateMatrixWorld(); const right = new THREE.Vector3().setFromMatrixColumn(t.camera.matrixWorld, 0); t.batch.set(0, { origin: [t.c[0] - right.x * t.bannerShift, t.c[1], t.c[2] - right.z * t.bannerShift] }); t.batch.commit(); }
      t.batch.view(t.camera, r.height); t.icons.view(t.camera, r.height);
      const px = t.info.capWorld * (r.height / (2 * Math.tan(THREE.MathUtils.degToRad(15)))) / d, I = t.info;
      const bits = [`capitals <b>${px.toFixed(1)} px</b> tall here`, `${fmt(t.batch.stats.glyphs)} glyphs in ${t.batch.stats.strings} strings`];
      if (I.repeats > 1 || I.runs) bits.push(`${I.repeats}× around ${I.runs} runs; the longest (${I.longest} squares) holds about ${I.perRun} letters`);
      else bits.push(`${I.lines} line${I.lines > 1 ? 's' : ''}${I.rect ? ` on a ${I.rect} face` : ''}${I.trunc ? `, cut to ${I.shown} of ${I.chars} characters` : `, all ${I.chars} characters`}`);
      t.foot.innerHTML = `${bits.join(' · ')}<br>${t.say}`; };
    tiles.push(t);
  }
  $('loading').remove(); await rebuild(); S.sync();
  $('caption').textContent = 'Drag a panel to turn it. Names are OpenAlex container signs made from subfield labels (the naming track will replace them); shells are British Library clusters used only as shapes; icons are placeholders.';
})();
