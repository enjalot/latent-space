/** Band of text around a shape, "like a sign wrapped around it".
 *
 *  A band is a closed loop of straight, axis-aligned runs at one height, walked so that text reads left to right from
 *  outside (the outward normal of a run is right x up). Three ways to get the loop:
 *    boxLoop(min, max)                 the four sides of a box
 *    girthLoop(shape, y0, y1, 'belt')  the bounding rectangle of the shell's cells between two heights: a square belt
 *    girthLoop(shape, y0, y1, 'hug')   the outline of those cells, following every step of the shell (after closing dents
 *                                      narrower than `close` cells, so the band is not chopped into runs too short for a word)
 *  Then: bandPlate(loop, ...) is the strip the text sits on (a BufferGeometry), and layoutBand(font, text, loop, ...) is
 *  the text: one string per run (ready for TextBatch.add), words never split across a corner. */
import * as THREE from 'three';
import { shape as shapeText } from './layout.js';

/** @returns loop = [{ a: [x, z], b: [x, z], right: [x, 0, z], normal: [x, 0, z], length }], in the units given */
export function boxLoop(min, max) {
  const [x0, , z0] = min, [x1, , z1] = max;
  return runs([[x0, z1], [x1, z1], [x1, z0], [x0, z0]]);
}
function runs(pts) {
  return pts.map((a, i) => { const b = pts[(i + 1) % pts.length], L = Math.hypot(b[0] - a[0], b[1] - a[1]), r = [(b[0] - a[0]) / L, 0, (b[1] - a[1]) / L];
    return { a, b, right: r, normal: [-r[2], 0, r[0]].map(v => v || 0), length: L }; });      // right x up(0,1,0) = (-rz, 0, rx)
}

/** The outline of a shell's cross-section between heights y0 <= y < y1 (cell units), as a loop.
 *  mode 'belt': bounding rectangle. mode 'hug': the outer outline of the union of those layers, dents narrower than
 *  `close` cells bridged first.  @returns loop (cell units; see boxLoop), longest run first in reading order */
export function girthLoop(shape, y0, y1, { mode = 'hug', close = 2 } = {}) {
  const { G, at } = shape, P = close + 1, W = G + 2 * P; let F = new Uint8Array(W * W);
  let x0 = G, x1 = -1, z0 = G, z1 = -1;
  for (let z = 0; z < G; z++) for (let x = 0; x < G; x++) for (let y = y0; y < y1; y++) if (at(x, y, z)) { F[(x + P) + W * (z + P)] = 1; x0 = Math.min(x0, x); x1 = Math.max(x1, x); z0 = Math.min(z0, z); z1 = Math.max(z1, z); break; }
  if (x1 < 0) return [];
  if (mode === 'belt') return startAtLongest(boxLoop([x0, 0, z0], [x1 + 1, 0, z1 + 1]));
  const morph = (src, grow) => { let s = src; for (let k = 0; k < close; k++) { const o = new Uint8Array(W * W);
    for (let z = 1; z < W - 1; z++) for (let x = 1; x < W - 1; x++) { const i = x + W * z; let v = grow ? 0 : 1;
      for (let dz = -1; dz <= 1; dz++) for (let dx = -1; dx <= 1; dx++) { const c = s[i + dx + W * dz]; if (grow) v |= c; else v &= c; } o[i] = v; } s = o; } return s; };
  if (close > 0) { const c = morph(morph(F, true), false); for (let i = 0; i < F.length; i++) F[i] |= c[i]; }
  // fill holes: flood the outside from a corner
  const out = new Uint8Array(W * W), q = [0]; out[0] = 1;
  while (q.length) { const i = q.pop(), x = i % W, z = Math.floor(i / W); for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { const X = x + dx, Z = z + dz; if (X < 0 || Z < 0 || X >= W || Z >= W) continue; const j = X + W * Z; if (!out[j] && !F[j]) { out[j] = 1; q.push(j); } } }
  const f = (x, z) => (x < 0 || z < 0 || x >= W || z >= W ? 0 : out[x + W * z] ? 0 : 1);
  // boundary edges, each walked with the shape on its left-hand... so that the outward normal is right x up
  const next = new Map(), key = (x, z) => x + (W + 1) * z;
  const edge = (ax, az, bx, bz) => { const k = key(ax, az); if (!next.has(k)) next.set(k, []); next.get(k).push([ax, az, bx, bz, false]); };
  for (let z = 0; z < W; z++) for (let x = 0; x < W; x++) { if (!f(x, z)) continue;
    if (!f(x, z + 1)) edge(x, z + 1, x + 1, z + 1);        // outward +z: text runs +x
    if (!f(x + 1, z)) edge(x + 1, z + 1, x + 1, z);        // outward +x: text runs -z
    if (!f(x, z - 1)) edge(x + 1, z, x, z);                // outward -z: text runs -x
    if (!f(x - 1, z)) edge(x, z, x, z + 1); }              // outward -x: text runs +z
  let best = [];
  for (const list of next.values()) for (const e of list) { if (e[4]) continue;
    const pts = []; let cur = e, dir = null;
    while (cur && !cur[4]) { cur[4] = true; const d = [Math.sign(cur[2] - cur[0]), Math.sign(cur[3] - cur[1])];
      if (!dir || d[0] !== dir[0] || d[1] !== dir[1]) { pts.push([cur[0] - P, cur[1] - P]); dir = d; }
      const cands = (next.get(key(cur[2], cur[3])) || []).filter(c => !c[4]);
      cur = cands.find(c => Math.sign(c[2] - c[0]) === d[0] && Math.sign(c[3] - c[1]) === d[1]) || cands[0]; }
    if (pts.length > 2) { const a = pts[0], b = pts[1], z = pts[pts.length - 1]; if ((b[0] - a[0]) * (a[1] - z[1]) === (b[1] - a[1]) * (a[0] - z[0]) && pts.length > 4) pts.shift(); }   // started mid-run
    const len = l => runs(l).reduce((s, r) => s + r.length, 0);
    if (pts.length >= 4 && (!best.length || len(pts) > len(best))) best = pts; }
  return startAtLongest(runs(best));
}
function startAtLongest(loop) { if (!loop.length) return loop; let k = 0; loop.forEach((r, i) => { if (r.length > loop[k].length) k = i; }); return loop.slice(k).concat(loop.slice(0, k)); }

/** The strip: one quad per run between heights y0 and y1, pushed `lift` out from the surface (uv.x runs 0..1 along
 *  each run, uv.y 0..1 up; aAlong = distance along the whole loop). Convex corners are closed by extending the runs. */
export function bandPlate(loop, { y0, y1, lift = 0.05 } = {}) {
  const pos = [], nor = [], uv = [], along = [], idx = []; let s = 0;
  loop.forEach((r, i) => {
    const prev = loop[(i + loop.length - 1) % loop.length], nxt = loop[(i + 1) % loop.length];
    const convexA = prev.right[0] * r.right[2] - prev.right[2] * r.right[0] < 0, convexB = r.right[0] * nxt.right[2] - r.right[2] * nxt.right[0] < 0;
    const ea = convexA ? lift : -lift, eb = convexB ? lift : -lift;
    const A = [r.a[0] + r.normal[0] * lift - r.right[0] * ea, r.a[1] + r.normal[2] * lift - r.right[2] * ea], B = [r.b[0] + r.normal[0] * lift + r.right[0] * eb, r.b[1] + r.normal[2] * lift + r.right[2] * eb];
    const v = pos.length / 3; pos.push(A[0], y0, A[1], B[0], y0, B[1], B[0], y1, B[1], A[0], y1, A[1]);
    for (let k = 0; k < 4; k++) nor.push(...r.normal); uv.push(0, 0, 1, 0, 1, 1, 0, 1); along.push(s, s + r.length, s + r.length, s);
    idx.push(v, v + 1, v + 2, v, v + 2, v + 3); s += r.length;
  });
  const g = new THREE.BufferGeometry(); g.setIndex(idx);
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setAttribute('aAlong', new THREE.Float32BufferAttribute(along, 1));
  return g;
}

/** Flow text along a loop. The text (plus a separator) repeats as many whole times as fit, spread evenly; a word that
 *  would cross a corner starts on the next run instead; runs shorter than minRun ems carry no text.
 *  @param size   world units per em (made smaller if the widest word would not fit the longest run)
 *  @param y      height of the middle of the capitals (world units)
 *  @returns { strings: [{ glyphs, origin, right, up, size }], repeats, used (share of the loop's length under text), perRepeat (ems) } */
export function layoutBand(font, text, loop, { size, y = 0, lift = 0.06, sep = '  ·  ', repeat = true, margin = 0.5, minRun = 3, tracking = 0, kerning = true, maxRepeats = Infinity, fitWords = true } = {}) {
  const o = { tracking, kerning };
  // never let a word be wider than the longest run: shrink the text instead
  if (fitWords) { const widest = Math.max(...text.trim().split(/\s+/).map(w => shapeText(font, w, o).width)), longest = Math.max(...loop.map(r => r.length)); size = Math.min(size, longest / (widest + 2 * margin)); }
  const total = loop.reduce((s, r) => s + r.length, 0) / size;
  const words = text.trim().split(/\s+/).map(w => shapeText(font, w, o)), space = font.space + tracking, sepW = shapeText(font, sep, o).width;
  const unit = words.reduce((s, w) => s + w.width, 0) + space * (words.length - 1);
  const usable = loop.reduce((s, r) => s + Math.max(0, r.length / size - 2 * margin), 0);
  const repeats = repeat ? Math.max(1, Math.min(maxRepeats, Math.floor(usable / (unit + sepW)))) : 1, gap = repeats > 1 || repeat ? Math.max(sepW, (usable - repeats * unit) / repeats) : 0;
  const strings = loop.map(r => ({ run: r, x: [], yy: [], id: [], pen: margin, room: r.length / size - margin }));
  const sepShape = shapeText(font, sep.trim(), o);
  let k = 0, placed = 0, usedEms = 0;
  const put = (S, sh) => { sh.cps.forEach((cp, i) => { const g = font.glyphs.get(cp); if (g.ink) { S.x.push(S.pen); S.yy.push(-font.capHeight / 2); S.id.push(g.i); } S.pen += sh.adv[i]; }); usedEms += sh.width; };
  const advance = () => { k++; return k < strings.length; };
  outer: for (let rep = 0; rep < repeats; rep++) {
    for (let w = 0; w < words.length; w++) { const sh = words[w];
      while (strings[k].run.length / size < minRun || strings[k].pen + sh.width > strings[k].room) {
        if (strings[k].pen <= margin + 1e-6 && strings[k].run.length / size >= minRun && sh.width > strings[k].room - margin) break;     // longer than a whole run: let it overflow rather than vanish
        if (!advance()) break outer; }
      put(strings[k], sh); strings[k].pen += space; }
    placed++;
    if (rep < repeats - 1 || repeat) {                    // the separator, centred in the gap
      const S = strings[k], lead = (gap - sepShape.width) / 2 - space;
      if (S.pen + Math.max(0, lead) + sepShape.width <= S.room) { S.pen += Math.max(0, lead); put(S, sepShape); S.pen += Math.max(0, lead) + space; }
      else if (!advance()) break;
    }
  }
  const out = strings.filter(S => S.id.length).map(S => { const r = S.run;
    return { glyphs: { n: S.id.length, x: S.x, y: S.yy, id: S.id }, origin: [r.a[0] + r.normal[0] * lift, y, r.a[1] + r.normal[2] * lift], right: r.right, up: [0, 1, 0], size, run: r }; });
  return { strings: out, repeats: placed, used: usedEms / Math.max(total, 1e-9), perRepeat: unit, size };
}
