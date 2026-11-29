/** cells: the INSIDE of a cluster. A room of about 300 cells (the leaf cells of a real British Library cluster, used as
 *  positions only), each standing for a paper (OpenAlex) or a passage (Wikipedia). Eight ways to show what a cell holds.
 *  The middle of each panel is the aim point; the cell nearest to it is "aimed at". */
import * as THREE from 'three';
import { $, fmt, createState, createGallery, pagesNav } from './common.js';
import { loadFontAtlas, createTextBatch, layoutInBox, layoutText, wrap, place, plateOf } from './lib/index.js';

$('nav').innerHTML = pagesNav('cells.html');
const FACES = [['plexcond-regular', 'IBM Plex Sans Condensed'], ['plexcond-medium', 'IBM Plex Sans Condensed Medium'], ['inter-regular', 'Inter'], ['inter-medium', 'Inter Medium'], ['overpass-regular', 'Overpass'], ['atkinson-regular', 'Atkinson Hyperlegible Next']];
const VARIANTS = [
  ['fit', 'Title fitted to the cube face', 'The whole title on each face, as large as lets it fit in five lines. Everything is there; from across the room the type is too small to read.'],
  ['big', 'Title in large type, cut to fit', 'Type a seventh of the face tall, four lines, then an ellipsis. Readable from further away; a long title shows only how it starts.'],
  ['icon', 'Icon far, title near', 'Far cells carry only an icon; a cell’s title fades in as you come near enough to read it. Little text is drawn at once.'],
  ['card', 'A title card under the aim point', 'Cells stay plain. The cell you aim at raises a card that faces you, at a fixed size on screen, with the whole title.'],
  ['cards', 'Cells as cards facing you', 'No cubes: every cell is a card that turns to face you. Always face-on, so every card that is big enough is readable; the room loses its solidity.'],
  ['spines', 'Cells as book spines', 'Thin upright blocks with the title running up the spine. Many fit side by side; reading sideways is slower and titles are cut short.'],
  ['plaques', 'Cells as plaques', 'Low wide blocks with a dark plate on each side. A wide shape suits a title: two lines of larger type.'],
  ['peek', 'Peek: the cell’s titles as a list', 'Aim at a cell and its ten titles fan out beside it as a list at reading size, as the picture peek does today.'],
];
const PAPER = '#e9e0cc', INK = '#191510', SLATE = '#232b3a', LIGHT = '#f4ead8', AMBER = '#f6c98b';
const gallery = createGallery(), fonts = new Map();
const fontOf = key => { if (!fonts.has(key)) fonts.set(key, loadFontAtlas(`./atlas/${key}.json`)); return fonts.get(key); };
const S = createState({ data: 'openalex', dist: 1.15, count: 335, size: 0.74, face: 'plexcond-regular', cells: 'paper', spin: 0.5 }, (K, key) => { if (key !== 'dist') return rebuild(); for (const t of tiles) t.aimed = -1; gallery.invalidate(); });
const k1 = $('knobs'), k2 = $('knobs2');
S.pills(k1, 'cells hold', 'data', [['openalex', 'OpenAlex papers'], ['wikipedia', 'Wikipedia passages']]);
S.slider(k1, 'distance', 'dist', 0.1, 2.4, 0.05, v => v.toFixed(2) + '×', 'Camera distance from the middle of the room, in room radii (under 1 is inside)');
S.pills(k1, 'density', 'count', [[80, '80 cells'], [160, '160'], [335, '335']]);
S.slider(k1, 'cell size', 'size', 0.4, 0.96, 0.02, v => Math.round(v * 100) + '%', 'Edge of a cube as a share of the grid step');
S.select(k2, 'typeface', 'face', FACES);
S.pills(k2, 'cells', 'cells', [['paper', 'paper, dark ink'], ['slate', 'slate, light ink']]);

let room, data, iconFont;
const boxGeo = new THREE.BoxGeometry(1, 1, 1);
const boxMat = () => new THREE.ShaderMaterial({ uniforms: { uColor: { value: new THREE.Color(PAPER) } },
  vertexShader: `varying vec3 vN; varying vec3 vP; void main(){ vN = normalMatrix * normal; vP = position; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.); }`,
  fragmentShader: `uniform vec3 uColor; varying vec3 vN; varying vec3 vP;
    void main(){ float l = .58 + .42 * max(dot(normalize(vN), normalize(vec3(-.35, .8, .5))), 0.); vec3 a = abs(vP); float e = max(min(a.x, a.y), max(min(a.y, a.z), min(a.x, a.z)));
      gl_FragColor = vec4(uColor * l * (1. - .35 * smoothstep(.46, .5, e)), 1.);
      #include <colorspace_fragment>
    }` });
const SIDES = [{ n: [0, 0, 1], r: [1, 0, 0] }, { n: [1, 0, 0], r: [0, 0, -1] }, { n: [0, 0, -1], r: [-1, 0, 0] }, { n: [-1, 0, 0], r: [0, 0, 1] }];

function build(t, variant, font, K) {
  for (const o of t.made) { t.root.remove(o); } t.made = []; for (const b of [t.batch, t.icons, t.aim]) b?.dispose();
  const add = o => { t.root.add(o); t.made.push(o); return o; }, cells = data[K.data].cells, paper = K.cells === 'paper', ink = paper ? INK : LIGHT, body = paper ? PAPER : SLATE;
  const n = Math.min(K.count, room.n), e = K.size, P = i => room.pos[room.order[i]], cell = i => cells[room.order[i] % cells.length], title = i => cell(i).titles[0];
  const batch = t.batch = createTextBatch(font, { glyphs: 60000, strings: 2048 }), icons = t.icons = createTextBatch(iconFont, { glyphs: 2048, strings: 2048 }), aim = t.aim = createTextBatch(font, { glyphs: 4096, strings: 32, depthTest: false });
  aim.object.renderOrder = 50; let shown = 0, total = 0, whole = 0, caps = 0;
  const boxes = (sx, sy, sz, color = body) => { const m = add(new THREE.InstancedMesh(boxGeo, boxMat(), n)), M = new THREE.Matrix4(); m.material.uniforms.uColor.value.set(color); m.frustumCulled = false;
    for (let i = 0; i < n; i++) { M.makeScale(sx, sy, sz).setPosition(...P(i)); m.setMatrixAt(i, M); } m.instanceMatrix.needsUpdate = true; return m; };
  const tally = (lay, text) => { shown += lay.shown; total += [...text].length; whole += lay.truncated ? 0 : 1; caps += lay.size * font.capHeight; };
  const iconOf = i => iconFont.glyphs.get([...iconFont.glyphs.keys()][(room.order[i] * 13 + 5) % iconFont.count]);
  const iconGlyph = g => ({ n: 1, x: [-(g.l + g.r) / 2], y: [-(g.b + g.t) / 2], id: [g.i] });
  const R = room.radius, near = R * 0.42, mid = R * 0.52, far = R * 0.64;                         // where titles give way to icons (variant 'icon')
  t.sx = e; t.sy = e;
  if (variant === 'fit' || variant === 'big' || variant === 'icon') {
    boxes(e, e, e);
    for (let i = 0; i < n; i++) { const text = title(i), p = P(i);
      const lay = variant === 'big' ? { ...layoutText(font, text, { maxWidth: 0.86 * 7.2, maxLines: 4 }), size: e / 7.2 } : layoutInBox(font, text, { width: 0.86 * e, height: 0.84 * e, maxLines: 5, minSize: e / 15 });
      tally(lay, text);
      for (const s of SIDES) { const o = [p[0] + s.n[0] * (e / 2 + 0.004), p[1], p[2] + s.n[2] * (e / 2 + 0.004)];
        batch.add({ glyphs: lay, origin: o, right: s.r, up: [0, 1, 0], size: lay.size, color: ink, fade: variant === 'icon' ? [near, mid] : [0, 0] });
        if (variant === 'icon') icons.add({ glyphs: iconGlyph(iconOf(i)), origin: o, right: s.r, up: [0, 1, 0], size: e * 0.62, color: ink, fade: [far, mid] }); } }
  } else if (variant === 'card' || variant === 'peek') {
    boxes(e, e, e);
    for (let i = 0; i < n; i++) { const p = P(i); for (const s of SIDES) icons.add({ glyphs: iconGlyph(iconOf(i)), origin: [p[0] + s.n[0] * (e / 2 + 0.004), p[1], p[2] + s.n[2] * (e / 2 + 0.004)], right: s.r, up: [0, 1, 0], size: e * 0.62, color: ink }); }
  } else if (variant === 'cards') {
    const w = e * 1.25, h = e * 0.8; t.sx = w; t.sy = h;
    for (let i = 0; i < n; i++) { const text = title(i), lay = layoutInBox(font, text, { width: w * 0.9, height: h * 0.82, maxLines: 4, minSize: h / 11 }); tally(lay, text);
      batch.add({ glyphs: lay, origin: P(i), mode: 'billboard', size: lay.size, color: ink, plate: [-w / 2 / lay.size, -h / 2 / lay.size, w / 2 / lay.size, h / 2 / lay.size], plateColor: body, plateOpacity: 1 }); }
    batch.plateMaterial.uniforms.uRadius.value = 0.25; batch.plateMaterial.depthWrite = true;
  } else if (variant === 'spines') {
    const w = e * 0.3, d = e * 0.8; boxes(w, e, d); t.sx = w;
    for (let i = 0; i < n; i++) { const text = title(i), p = P(i), lay = layoutInBox(font, text, { width: e * 0.9, height: w * 0.86, maxLines: 2, minSize: w / 3.2, lineHeight: 1.1 }); tally(lay, text);
      for (const z of [1, -1]) batch.add({ glyphs: lay, origin: [p[0], p[1], p[2] + z * (d / 2 + 0.004)], right: [0, 1, 0], up: [-z, 0, 0], size: lay.size, color: ink }); }
  } else if (variant === 'plaques') {
    const h = e * 0.46, w = Math.min(0.97, e * 1.3); boxes(w, h, w); t.sx = w; t.sy = h;
    for (let i = 0; i < n; i++) { const text = title(i), p = P(i), lay = layoutInBox(font, text, { width: w * 0.9, height: h * 0.78, maxLines: 2, minSize: h / 4.2, lineHeight: 1.12 }); tally(lay, text);
      for (const s of SIDES) batch.add({ glyphs: lay, origin: [p[0] + s.n[0] * (w / 2 + 0.004), p[1], p[2] + s.n[2] * (w / 2 + 0.004)], right: s.r, up: [0, 1, 0], size: lay.size, color: LIGHT,
        plate: [-w * 0.47 / lay.size, -h * 0.43 / lay.size, w * 0.47 / lay.size, h * 0.43 / lay.size], plateColor: '#10141c', plateOpacity: 1 }); }
    batch.plateMaterial.uniforms.uRadius.value = 0.12;
  }
  t.mark = add(new THREE.LineSegments(new THREE.EdgesGeometry(boxGeo), new THREE.LineBasicMaterial({ color: AMBER }))); t.mark.visible = false;
  batch.commit(); icons.commit(); aim.commit(); add(batch.object); add(icons.object); add(aim.object);
  t.variant = variant; t.n = n; t.font = font; t.aimed = -1; t.P = P; t.cell = cell;
  t.tally = total ? { shown: shown / total, whole: whole / n, cap: caps / n } : null;
}

/** the card or list raised by the cell aimed at (variants 'card' and 'peek'): drawn at a fixed size on screen */
function raise(t, i, K) {
  const a = t.aim, f = t.font, c = t.cell(i), p = t.P(i); a.clear();
  const EM = 14, head = { mode: 'billboard', origin: p }, x0 = t.edgePx / 2 / EM + 1.2, W = 19;          // the card starts just right of the cell
  const shift = (g, dx, dy) => ({ ...g, x: g.x.map(v => v + dx + g.width / 2), y: g.y.map(v => v + dy) });
  const kicker = text => layoutText(f, text.toUpperCase(), { maxWidth: W / 0.8, maxLines: 1, align: 'left', tracking: 0.06 });
  if (t.variant === 'card') {
    const body = K.data === 'wikipedia' ? c.passage + '…' : c.titles[0], lay = layoutText(f, body, { maxWidth: W, maxLines: 6, align: 'left' }), kick = kicker(K.data === 'wikipedia' ? c.titles[0] : c.topic);
    const H = lay.height + 2.6, y0 = -H / 2;
    a.add({ ...head, size: 1, px: [EM, EM], glyphs: shift(lay, x0 + 0.9, y0 + 0.7 + lay.height / 2), color: LIGHT, plate: [x0, y0, x0 + W + 1.8, y0 + H], plateColor: '#0b0f16', plateOpacity: 0.95 });
    a.add({ ...head, size: 1, px: [EM * 0.8, EM * 0.8], glyphs: shift(kick, (x0 + 0.9) / 0.8, (y0 + H - 1.15) / 0.8), color: AMBER });
  } else {
    const rows = c.titles.slice(0, 10), LH = 1.5, top = rows.length * LH / 2, kick = kicker(K.data === 'wikipedia' ? 'articles beside ' + c.titles[0] : c.topic);
    a.add({ ...head, size: 1, px: [EM * 0.8, EM * 0.8], glyphs: shift(kick, (x0 + 0.9) / 0.8, (top + 0.75) / 0.8), color: AMBER, plate: [x0 / 0.8, (-top - 0.6) / 0.8, (x0 + W + 1.8) / 0.8, (top + 2.0) / 0.8], plateColor: '#0b0f16', plateOpacity: 0.95 });
    rows.forEach((text, k) => { const lay = layoutText(f, text, { maxWidth: W, maxLines: 1, align: 'left' }); a.add({ ...head, size: 1, px: [EM, EM], glyphs: shift(lay, x0 + 0.9, top - (k + 0.5) * LH), color: k ? '#d8cfbc' : LIGHT }); });
  }
  a.commit(); t.aimed = i; t.mark.visible = true; t.mark.position.set(...p); t.mark.scale.set(t.sx * 1.04, t.sy * 1.04, t.sx * 1.04);
}

const tiles = [];
async function rebuild() {
  const K = S.K, tok = ++rebuild.tok, font = await fontOf(K.face); if (tok !== rebuild.tok) return;
  const t0 = performance.now(); tiles.forEach((t, i) => { build(t, VARIANTS[i][0], font, K); t.view.classList.toggle('light', false); });
  lab.buildMs = performance.now() - t0; gallery.invalidate(); lab.ready = true; fitTable(font);
}
rebuild.tok = 0;

/** How many characters of a title fit on a square face when the capitals may not be smaller than `cap` pixels: measured
 *  on all 3,200 titles of the chosen data, for each typeface, by laying each title out. */
async function fitTable(font) {
  const K = S.K, tok = rebuild.tok, titles = data[K.data].cells.flatMap(c => c.titles), EDGES = [32, 48, 64, 96, 128, 192], CAP = 8;
  const faces = ['plexcond-regular', 'inter-regular', 'overpass-regular', 'atkinson-regular'], fs = await Promise.all(faces.map(fontOf)); if (tok !== rebuild.tok) return;
  const med = a => { const s = Float64Array.from(a).sort(); return s[s.length >> 1]; };
  let html = `<table class="num"><tr><th>face on screen</th><th>lines at ${CAP} px capitals</th>${fs.map(f => `<th>${f.name.replace(' Regular', '')}</th>`).join('')}</tr>`;
  for (const E of EDGES) { html += `<tr><td>${E} × ${E} px</td>`; let first = true;
    for (const f of fs) { const em = CAP / f.capHeight, lines = Math.max(1, Math.floor((0.84 * E / em - f.capHeight) / 1.18 + 1)); let whole = 0; const got = [];
      for (let i = 0; i < titles.length; i += 4) { const w = wrap(f, titles[i], { maxWidth: 0.86 * E / em, maxLines: lines }); got.push(w.shown); whole += w.truncated ? 0 : 1; }
      if (first) { html += `<td>${lines}</td>`; first = false; }
      html += `<td>${med(got)} characters · ${Math.round(whole / got.length * 100)}% whole</td>`; }
    html += '</tr>'; }
  const L = med(titles.map(t => [...t].length));
  $('fit').innerHTML = html + `</table><p class="note">Measured by laying out ${fmt(Math.ceil(titles.length / 4))} of the ${fmt(titles.length)} ${K.data === 'openalex' ? 'OpenAlex' : 'Wikipedia'} titles in this room (median length ${L} characters) at capitals ${CAP} pixels tall, the smallest size the optical reader still read reliably face-on and turned 30° (see the techniques page). “Whole” is the share of titles shown without an ellipsis.</p>`;
}

const lab = window.lab = { ready: false, K: S.K, tiles, gallery, set(o) { lab.ready = false; return S.set(o); } };
(async () => {
  let shells; [shells, data, iconFont] = await Promise.all([fetch('./data/shells.json').then(r => r.json()).then(j => j.shells), fetch('./data/cells.json').then(r => r.json()), loadFontAtlas('./atlas/icons-placeholder.json')]);
  const sh = shells[3], lc = sh.leafCells, n = lc.length / 4, pos = []; let c = [0, 0, 0];
  for (let i = 0; i < n; i++) { pos.push([lc[i * 4] + 0.5, lc[i * 4 + 1] + 0.5, lc[i * 4 + 2] + 0.5]); for (let a = 0; a < 3; a++) c[a] += pos[i][a] / n; }
  for (const p of pos) for (let a = 0; a < 3; a++) p[a] -= c[a];
  // a fixed shuffle, so "80 cells" is a spread-out subset of the 335
  const order = pos.map((_, i) => i); let s = 99; for (let i = n - 1; i > 0; i--) { s = (s * 1103515245 + 12345) >>> 0; const j = s % (i + 1); [order[i], order[j]] = [order[j], order[i]]; }
  room = { n, pos, order, radius: Math.max(...pos.map(p => Math.hypot(...p))) };
  for (let i = 0; i < VARIANTS.length; i++) {
    const t = gallery.addTile({ why: `${i + 1} of ${VARIANTS.length}`, name: VARIANTS[i][1], viewClass: 'wide16', fov: 50 }); t.orbit = true; t.theta = S.K.spin; t.phi = 0.12; t.made = []; t.root = new THREE.Group(); t.scene.add(t.root); t.say = VARIANTS[i][2];
    const v = new THREE.Vector3();
    t.before = (r, dpr) => { if (!t.batch) return; const d = room.radius * S.K.dist, K = S.K;
      t.camera.position.set(Math.sin(t.theta) * Math.cos(t.phi), Math.sin(t.phi), Math.cos(t.theta) * Math.cos(t.phi)).multiplyScalar(d); t.camera.near = 0.05; t.camera.far = room.radius * 8; t.camera.lookAt(0, 0, 0); t.camera.updateMatrixWorld(); t.camera.updateProjectionMatrix();
      for (const b of [t.batch, t.icons, t.aim]) b.view(t.camera, r.height);
      // the cell aimed at: nearest to the middle of the view, among those in front and not too far
      let best = -1, score = Infinity, bz = 1; const ppu = r.height / (2 * Math.tan(THREE.MathUtils.degToRad(25)));
      for (let i = 0; i < t.n; i++) { const p = t.P(i); v.set(p[0], p[1], p[2]).applyMatrix4(t.camera.matrixWorldInverse); if (v.z > -0.6) continue; const off = Math.hypot(v.x, v.y) / -v.z, sc = off * 6 + -v.z / room.radius; if (sc < score) { score = sc; best = i; bz = -v.z; } }
      const edge = t.sy * ppu / bz; t.edgePx = t.sx * ppu / bz;
      if ((t.variant === 'card' || t.variant === 'peek') && best >= 0 && best !== t.aimed) raise(t, best, K);
      const T = t.tally, st = t.batch.stats, ic = t.icons.stats;
      const bits = [`aimed cell <b>${Math.round(edge)} px</b> tall on screen`];
      if (T) bits.push(`capitals <b>${(T.cap * ppu / bz).toFixed(1)} px</b> there`, `${Math.round(T.shown * 100)}% of all title characters drawn, ${Math.round(T.whole * 100)}% of titles whole`);
      bits.push(`${fmt(st.glyphs + ic.glyphs + t.aim.stats.glyphs)} glyphs, ${(st.glyphBytes + ic.glyphBytes + st.stringBytes + ic.stringBytes) / 1e6 < 0.1 ? Math.round((st.glyphBytes + ic.glyphBytes + st.stringBytes + ic.stringBytes) / 1e3) + ' KB' : ((st.glyphBytes + ic.glyphBytes + st.stringBytes + ic.stringBytes) / 1e6).toFixed(2) + ' MB'} of buffers`);
      t.foot.innerHTML = `${bits.join(' · ')}<br>${t.say}`; };
    tiles.push(t);
  }
  $('loading').remove(); await rebuild(); S.sync();
  $('caption').textContent = 'Drag a panel to look around; the distance slider flies you in. Positions are the leaf cells of one British Library cluster (335 of them); each cell stands for a paper or a passage and holds ten titles. Icons are placeholders.';
})();
