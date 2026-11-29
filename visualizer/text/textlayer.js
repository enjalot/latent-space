/** textlayer: ALL in-world text of the text-world prototype goes through this one small interface, so the renderer
 *  behind it can be swapped in one place. Today it is the render track's library (./textlib, kept in this folder since
 *  2026-11-29; the render lab pages link to it): a pre-baked distance-field font atlas, one instanced draw for every glyph, one for every plate.
 *
 *    const assets = await loadTextAssets();                 // { font, icons }: the typeface and a set of icons, once per page
 *    const icons = await loadIconSet(url, 'topic');         // another icon set: { font, glyphOf(key) } (see below)
 *    const layer = createTextLayer(assets, { depthTest });  // layer.object goes into the scene; units = its parent's
 *    layer.addSign({ text, at, size, ... })                 // a camera-facing sign standing on a point
 *    layer.addIcon({ key, at, size, ... })                  // a camera-facing (or fixed) icon, optionally on a round medallion
 *    layer.addBand({ item, text })                          // text wrapped around a cuboid shell like a sign band
 *    layer.addFaceName({ item, text })                      // the name written large on the shell's biggest flat faces
 *    layer.addCellTitle({ centre, side, text, icon, show }) // a cube's four upright faces: its title and / or its icon
 *    layer.show(handle, on)                                 // labels are switched, never rebuilt, while flying
 *    layer.update(camera, heightPx)                         // every frame, before rendering
 *
 *  Every add returns a handle ({ t: [text string ids], i: [icon string ids], ... }). Does not decide WHAT is shown when:
 *  labels.js (outside a cluster) and cell.js (inside) do. */
import * as THREE from 'three';
import { loadFontAtlas, fontFromJson, createTextBatch, layoutText, layoutInBox, girthLoop, layoutBand, solidFromCells, closeShape, faceRects, DIRS, FACE_FRAME } from './textlib/index.js';

const ATLAS = '/hunt-lab/data/text/render/atlas/';
export const INK = '#f4ead8', PLATE = '#0b0f17', HOT = '#ffd9a0';
let assets = null;
/** An icon set is { font (an atlas in the library's format), glyphOf(key) -> glyph or null, name, placeholder? }.
 *  @returns {Promise<{font, icons}>} the typeface, and the render track's placeholder symbols as the icon set: any
 *  integer key gets one of its 44 symbols (the same key always the same symbol; they mean nothing) */
export function loadTextAssets() {
  return assets ||= Promise.all([loadFontAtlas(ATLAS + 'plexcond-semibold.json'), loadFontAtlas(ATLAS + 'icons-placeholder.json')])
    .then(([font, f]) => { const keys = [...f.glyphs.keys()].filter(cp => f.glyphs.get(cp).ink).sort((a, b) => a - b);
      return { font, icons: { font: f, name: 'placeholder symbols', placeholder: true, glyphOf: key => f.glyphs.get(keys[((key % keys.length) + keys.length) % keys.length]) } }; });
}
/** An icon atlas whose JSON also carries a table { key: icon index } under `table` (pipeline/textworld/build_icons.py):
 *  glyphOf(key) is that icon, or null when the key has none. */
const iconSets = new Map();
export function loadIconSet(url, table) {
  if (!iconSets.has(url)) iconSets.set(url, (async () => {
    const [j, bitmap] = await Promise.all([fetch(url).then(r => { if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`); return r.json(); }),
      fetch(url.replace(/\.json$/, '.png')).then(r => { if (!r.ok) throw new Error(`icon atlas: HTTP ${r.status}`); return r.blob(); }).then(b => createImageBitmap(b, { premultiplyAlpha: 'none', colorSpaceConversion: 'none', imageOrientation: 'none' }))]);
    const texture = new THREE.Texture(bitmap); texture.flipY = false; texture.premultiplyAlpha = false; texture.colorSpace = THREE.NoColorSpace; texture.generateMipmaps = false; texture.minFilter = texture.magFilter = THREE.LinearFilter; texture.needsUpdate = true;
    const font = fontFromJson(j, texture), map = j[table] || {};
    return { font, name: j.name, count: font.count, glyphOf: key => { const i = map[key]; return i === undefined ? null : font.glyphs.get(0xE000 + i) || null; } };
  })().catch(err => { iconSets.delete(url); throw err; }));
  return iconSets.get(url);
}

/** Icons from a plain coverage bitmap (the icons track's 32 / 64 px atlases: grey, one square cell per icon in a grid).
 *  The coverage is read as a very short distance field (edge at one half), so the same batch draws them.
 *  indexOf(key) -> cell index or -1 (no icon: the caller shows a monogram). */
export async function loadBitmapIcons(pngUrl, cell, indexOf, name = 'icons') {
  const bitmap = await fetch(pngUrl).then(r => { if (!r.ok) throw new Error(`icon atlas: HTTP ${r.status}`); return r.blob(); }).then(b => createImageBitmap(b, { premultiplyAlpha: 'none', colorSpaceConversion: 'none', imageOrientation: 'none' }));
  const texture = new THREE.Texture(bitmap); texture.flipY = false; texture.premultiplyAlpha = false; texture.colorSpace = THREE.NoColorSpace; texture.generateMipmaps = false; texture.minFilter = texture.magFilter = THREE.LinearFilter; texture.needsUpdate = true;
  const cols = Math.floor(bitmap.width / cell), n = cols * Math.floor(bitmap.height / cell), glyphs = [];
  for (let i = 0; i < n; i++) { const x = (i % cols) * cell, y = Math.floor(i / cols) * cell; glyphs.push(0xE000 + i, 1, 0, 0, 1, 1, x + 0.5, y + 0.5, x + cell - 0.5, y + cell - 0.5); }
  const font = fontFromJson({ name, type: 'sdf', size: cell, range: 2, w: bitmap.width, h: bitmap.height, ascender: 1, descender: 0, lineHeight: 1, capHeight: 1, xHeight: 1, glyphs, kerning: [] }, texture);
  return { font, name, glyphOf: key => { const i = indexOf(key); return i >= 0 ? font.glyphs.get(0xE000 + i) || null : null; } };
}

const shapes = new WeakMap();           // a shell's closed solid, made once per shell
const shapeOf = vox => { if (!shapes.has(vox)) shapes.set(vox, closeShape(solidFromCells(vox.cells, vox.g))); return shapes.get(vox); };

export function createTextLayer({ font, icons }, { depthTest = true, glyphs = 8192, strings = 512 } = {}) {
  const text = createTextBatch(font, { glyphs, strings, depthTest }), ic = createTextBatch(icons.font, { glyphs: 256, strings: 256, depthTest });
  ic.plateMaterial.uniforms.uRadius.value = 9;                    // an icon's plate is a disc: the medallion
  text.plateMaterial.uniforms.uRadius.value = 0.07;               // nearly square plates: the world is made of flat squares
  const object = new THREE.Group(); object.add(text.object, ic.object);
  let dirty = true;
  const iconGlyph = key => { const g = icons.glyphOf(key); return g ? { n: 1, x: [-(g.l + g.r) / 2], y: [-(g.b + g.t) / 2], id: [g.i] } : null; };
  const shift = (lay, dy) => ({ n: lay.n, x: lay.x, y: lay.y.map(v => v + dy), id: lay.id });
  /** cell coordinates of a shell item -> the layer's units */
  const frame = item => { const k = 2 * item.size / item.vox.g; return { k, p: c => [item.position[0] - item.size + c[0] * k, item.position[1] - item.size + c[1] * k, item.position[2] - item.size + c[2] * k] }; };

  const api = {
    object, font, belts: 0, hasIcon: key => !!icons.glyphOf(key),
    /** A camera-facing sign whose bottom middle stands on `at`. size = units per em; px = [min, max] size of an em on screen.
     *  lift: ems (of this sign) to raise it by, e.g. to clear an icon under it.  @returns handle with box { w, h } in ems */
    addSign({ text: s, sub = '', at, size, color = INK, plate = true, plateOpacity = 0.84, px = [0, 0], maxWidth = 13, maxLines = 2, lift = 0, halo = 0, weight = 0, upper = false, tracking = 0 }) {
      // sub: a second, smaller line under the name (key terms), on the same plate
      const K = 0.6, sl = sub ? layoutText(font, sub, { maxWidth: maxWidth * 1.25 / K, maxLines: 1 }) : null, Hs = sl ? (sl.bounds[3] - sl.bounds[1]) * K + 0.26 : 0;
      const lay = layoutText(font, upper ? s.toUpperCase() : s, { maxWidth, maxLines, tracking }), H = lay.bounds[3] - lay.bounds[1], my = plate ? 0.36 : 0, dy = -lay.bounds[1] + my + lift + Hs, W = Math.max(lay.bounds[2] - lay.bounds[0], sl ? (sl.bounds[2] - sl.bounds[0]) * K : 0);
      const id = text.add({ glyphs: shift(lay, dy), origin: at, right: [1, 0, 0], up: [0, 1, 0], size, mode: 'billboard', color, px, halo, haloColor: PLATE, weight, opacity: 0,
        plate: plate ? [-W / 2 - 0.5, lift, W / 2 + 0.5, lift + H + 2 * my + Hs] : null, plateColor: PLATE, plateOpacity });
      const ids = [id]; if (sl) ids.push(text.add({ glyphs: shift(sl, (my * 0.9 + lift) / K - sl.bounds[1]), origin: at, right: [1, 0, 0], up: [0, 1, 0], size: size * K, mode: 'billboard', color: '#aebfc9', px: [px[0] * K, px[1] * K], opacity: 0 }));
      dirty = true; return { t: ids, i: [], at, size, px, w: W + (plate ? 1 : 0), h: H + 2 * my + Hs, lift, on: false, name: 1 };
    },
    /** An icon. key: any integer (the icon set maps it to a drawing). medallion: a dark disc behind it.
     *  Camera-facing and standing on `at` unless right / up are given (then it lies in that plane, centred on `at`).
     *  @returns handle, or null when the icon set has nothing for this key */
    addIcon({ key, at, size, color = INK, px = [0, 0], medallion = false, right = null, up = null, fade = null, lift = 0 }) {
      const fixed = !!right, g = iconGlyph(key), R = 0.78, dy = fixed ? 0 : R + lift; if (!g) return null;
      const id = ic.add({ glyphs: shift(g, dy), origin: at, right: right || [1, 0, 0], up: up || [0, 1, 0], size, mode: fixed ? 'fixed' : 'billboard', color, px, opacity: fixed ? 1 : 0,
        plate: medallion ? [-R, dy - R, R, dy + R] : null, plateColor: PLATE, plateOpacity: 0.88, ...(fade ? { fade } : {}) });
      dirty = true; return { t: [], i: [id], at, size, px, w: 2 * R, h: 2 * R, lift, on: fixed };
    },
    /** Text wrapped around a cuboid shell (item.vox: cells of a g^3 grid; item.position, item.size), on a dark belt.
     *  fade: [start, end] distance over which it goes away (layer units).  @returns handle, or null when no run can carry a word */
    addBand({ item, text: s, color = INK, fade = [0, 0], upper = true }) {
      const shape = shapeOf(item.vox), G = shape.G, f = frame(item);
      let lo = G, hi = -1; for (let k = 1; k < item.vox.cells.length; k += 4) { lo = Math.min(lo, item.vox.cells[k]); hi = Math.max(hi, item.vox.cells[k]); }
      const tall = hi - lo + 1, hBand = tall >= 9 ? 2 : 1, y0 = Math.max(lo, Math.round((lo + hi + 1) / 2 - hBand / 2)), y1 = y0 + hBand, label = upper ? s.toUpperCase() : s;
      // the belt hugs every step of the shell; where that leaves no run long enough for the widest word at full size, a
      // straight belt around the bounding rectangle of those layers is used instead (it stands off the shell where it steps back)
      const lay = mode => { const lp = girthLoop(shape, y0, y1, { mode, close: 2 }); return lp.length ? { loop: lp, band: layoutBand(font, label, lp, { size: hBand * 0.6, y: (y0 + y1) / 2, lift: 0.07, maxRepeats: 3 }) } : null; };
      let pick = lay('hug'); const ok = p => p && p.band.strings.length;
      if (!ok(pick) || pick.band.size < hBand * 0.55) { const alt = lay('belt'); if (ok(alt) && (!ok(pick) || alt.band.size > pick.band.size * 1.15)) { pick = alt; api.belts++; } }
      const band = ok(pick) ? pick.band : null, loop = pick?.loop;
      if (!band || !band.strings.length) return null;
      const h = { t: [], i: [], on: true }, em = band.size, half = hBand / 2 / em;
      for (const r of loop) h.t.push(text.add({ glyphs: null, origin: f.p([r.a[0] + r.normal[0] * 0.05, (y0 + y1) / 2, r.a[1] + r.normal[2] * 0.05]), right: r.right, up: [0, 1, 0], size: em * f.k, mode: 'fixed', fade,
        plate: [-0.05 / em, -half, r.length / em + 0.05 / em, half], plateColor: PLATE, plateOpacity: 0.9 }));
      for (const st of band.strings) h.t.push(text.add({ glyphs: st.glyphs, origin: f.p(st.origin), right: st.right, up: st.up, size: st.size * f.k, mode: 'fixed', color, fade, weight: 0.015 }));
      dirty = true; return h;
    },
    /** The name written on the largest flat rectangle of each upright side of a shell, as large as fits (up to 3 lines). */
    addFaceName({ item, text: s, color = INK, fade = [0, 0], upper = true }) {
      const shape = shapeOf(item.vox), f = frame(item), h = { t: [], i: [], on: true }, seen = new Set();
      for (const r of faceRects(shape, { dirs: [0, 1, 4, 5], aspect: 4 })) {
        if (seen.has(r.d) || r.w < 2) continue; seen.add(r.d);
        const lay = layoutInBox(font, upper ? s.toUpperCase() : s, { width: r.w * 0.9, height: r.h * 0.84, maxLines: 3 });
        h.t.push(text.add({ glyphs: lay, origin: f.p(r.centre.map((v, a) => v + r.normal[a] * 0.07)), right: r.right, up: r.up, size: lay.size * f.k, mode: 'fixed', color, fade, weight: 0.02, halo: 0.07, haloColor: PLATE }));
      }
      dirty = true; return h.t.length ? h : null;
    },
    /** A cube's four upright faces. show: 'title' | 'icon' | 'both' (icon from far, title from near: swap at distance `swap`). */
    addCellTitle({ centre, side, text: s, icon = 0, mono = '', show = 'title', swap = 1, color = INK, iconColor = INK }) {
      // a cell without an icon shows a monogram (two initials) where the icon would be
      const noIcon = show !== 'title' && !icons.glyphOf(icon), ml = noIcon && mono ? layoutInBox(font, mono, { width: side * 0.7, height: side * 0.5, maxLines: 1 }) : null;
      if (noIcon && !ml) show = 'title';
      const h = { t: [], i: [], on: true }, lay = show !== 'icon' && s ? layoutInBox(font, s, { width: side * 0.86, height: side * 0.8, maxLines: 4, lineHeight: 1.12 }) : null;
      const tf = show === 'both' ? [swap * 0.85, swap * 1.15] : [0, 0], icf = show === 'both' ? [swap * 1.15, swap * 0.85] : null;
      for (const d of [0, 1, 4, 5]) { const n = DIRS[d], { right, up } = FACE_FRAME[d], o = centre.map((v, a) => v + n[a] * side * 0.505);
        if (lay) h.t.push(text.add({ glyphs: lay, origin: o, right, up, size: lay.size, mode: 'fixed', color, fade: tf, halo: 0.06, haloColor: PLATE, weight: 0.015 }));
        if (show !== 'title' && ml) h.t.push(text.add({ glyphs: ml, origin: o, right, up, size: ml.size, mode: 'fixed', color: iconColor, fade: icf || [0, 0], weight: 0.03 }));
        else if (show !== 'title') h.i.push(...api.addIcon({ key: icon, at: o, size: side * 0.62, color: iconColor, right, up, fade: icf }).i); }
      dirty = true; return h;
    },
    /** switch a label on or off (opacity; nothing is rebuilt) */
    show(h, on, opacity = 1) { if (!h || (h.on === on && h.opacity === opacity)) return; h.on = on; h.opacity = opacity; const o = on ? opacity : 0; for (const id of h.t) text.set(id, { opacity: o }); for (const id of h.i) ic.set(id, { opacity: o }); dirty = true; },
    tint(h, color) { if (!h || h.color === color) return; h.color = color; text.set(h.t[0], { color }); dirty = true; },
    clear() { text.clear(); ic.clear(); dirty = true; },
    update(camera, heightPx) { if (dirty) { text.commit(); ic.commit(); dirty = false; } text.view(camera, heightPx); ic.view(camera, heightPx); },
    get stats() { const a = text.stats, b = ic.stats; return { glyphs: a.glyphs + b.glyphs, strings: a.strings + b.strings, bytes: a.glyphBytes + a.stringBytes + b.glyphBytes + b.stringBytes, draws: a.drawCalls + b.drawCalls }; },
    dispose() { text.dispose(); ic.dispose(); },
  };
  return api;
}

/** Which camera-facing labels are drawn this moment: nearest first within a priority, none overlapping on screen.
 *  A label: { handle, layer, at (THREE.Vector3, in `root`'s units), range: [near, far] (units; shown between them), priority (lower wins), centred? }
 *  @returns how many are shown */
const v = new THREE.Vector3(), wp = new THREE.Vector3(), cl = new THREE.Vector3(), fw = new THREE.Vector3();
export function declutter(labels, { camera, root, width, height, pxPerUnit, margin = 5, top = 58, occluders = null }) {
  root.updateWorldMatrix(true, false); const scale = root.matrixWorld.getMaxScaleOnAxis(), cands = [];
  // occluders: [{ position: [x, y, z], reach }] in root's units. A label whose anchor is behind another shape (a ball of
  // 0.7 x its reach on the line of sight) is left out, so labels drawn over everything do not name what you cannot see.
  const cam = root.worldToLocal(cl.copy(camera.position)); camera.getWorldDirection(fw);
  const hidden = L => { const ax = L.at.x - cam.x, ay = L.at.y - cam.y, az = L.at.z - cam.z, len2 = ax * ax + ay * ay + az * az;
    for (let k = 0; k < occluders.length; k++) { if (k === L.item) continue; const o = occluders[k], p = o.position, cx = p[0] - cam.x, cy = p[1] - cam.y, cz = p[2] - cam.z, t = (cx * ax + cy * ay + cz * az) / len2;
      if (t <= 0.02 || t >= 0.97) continue; const dx = cx - ax * t, dy = cy - ay * t, dz = cz - az * t, r = o.reach * 0.7; if (dx * dx + dy * dy + dz * dz < r * r) return true; }
    return false; };
  for (const L of labels) {
    L.want = false; if (L.off) continue;
    wp.copy(L.at).applyMatrix4(root.matrixWorld); const dist = wp.distanceTo(camera.position), d = dist / scale;
    if (d < L.range[0] || d > L.range[1]) continue;
    v.copy(wp).project(camera); if (v.z > 1 || v.z < -1 || Math.abs(v.x) > 1.15 || Math.abs(v.y) > 1.15) continue;
    const h = L.handle; let em = h.size * scale * pxPerUnit / Math.max(dist, 1e-6); if (h.px[0]) em = Math.max(em, h.px[0]); if (h.px[1]) em = Math.min(em, h.px[1]);
    em *= dist / Math.max(1e-3, wp.sub(camera.position).dot(fw));      // the library sizes a string by its distance, so off the middle of the screen it is drawn larger
    if (em < 6) continue;
    const x = (v.x + 1) / 2 * width, y = (1 - v.y) / 2 * height, w = h.w * em, hh = h.h * em, y1 = y - h.lift * em;
    L.rect = [x - w / 2 - margin, y1 - hh - margin, x + w / 2 + margin, y1 + margin]; if (L.rect[3] < top) continue;
    if (occluders && L.item >= 0 && L.priority >= 2 && hidden(L)) continue;
    L.key = L.priority * 1e9 + dist * (h.on ? 0.8 : 1) * (L.weight ?? 1); cands.push(L);        // aimed first, then nearer, then larger (weight < 1 for a fuller cluster)
  }
  cands.sort((a, b) => a.key - b.key);
  const kept = [];
  for (const L of cands) { const r = L.rect; let hit = false;
    if (L.after && !L.after.want) continue;                // a name over an icon only shows with its icon (which it may touch)
    for (const o of kept) { if (o === L.after?.rect) continue; if (r[0] < o[2] && r[2] > o[0] && r[1] < o[3] && r[3] > o[1]) { hit = true; break; } }
    if (hit) continue;
    L.want = true; kept.push(r); }
  let shown = 0; for (const L of labels) { L.layer.show(L.handle, L.want, L.opacity ?? 1); if (L.want) shown++; }
  return shown;
}
