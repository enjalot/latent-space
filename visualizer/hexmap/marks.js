/** marks: the 2D marks of the design system drawn over the map (names, count pills, a text cell's words), from the
 *  design study's renderer (experiments/hexmap-design/render.js) so they look and behave the same: constant screen size,
 *  type sizes in fixed steps, labels wrapped to the hexagon and never hyphenated. Pure drawing: every value comes from a
 *  theme layer resolved at the current zoom (keyframes.js). */
import { css } from './keyframes.js';

export const SQ3 = Math.sqrt(3);
/** counts as people read them: 999, 1.2K, 12K, 1.2M */
export const shortCount = n => (n < 1000 ? String(n) : n < 9950 ? (n / 1000).toFixed(1).replace(/\.0$/, '') + 'K' : n < 1e6 ? Math.round(n / 1000) + 'K' : (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M');
/** half the width of a pointy-top hexagon of circumradius R at height y from its middle */
export const hexHalf = (y, R) => { y = Math.abs(y); return y <= R / 2 ? SQ3 / 2 * R : SQ3 * Math.max(0, R - y); };

// measured widths, keyed by font: a pan or a zoom inside one type size measures nothing new
let MW = new Map();
export const resetMeasures = () => { MW = new Map(); };      // a face arrived: widths measured with a fallback are wrong
export const mw = (ctx, s) => { const key = ctx.font + '|' + ctx.letterSpacing + '|' + s; let v = MW.get(key); if (v === undefined) { if (MW.size > 120000) MW = new Map(); v = ctx.measureText(s).width; MW.set(key, v); } return v; };

export function setFont(ctx, T, stack, size) { ctx.font = `${T.italic ? 'italic ' : ''}${T.weight || 400} ${size}px ${stack}`; ctx.letterSpacing = `${((T.tracking || 0) * size).toFixed(2)}px`; }
function rrect(ctx, x, y, w, h, r) { r = Math.max(0, Math.min(r, w / 2, h / 2)); ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }
/** a plate behind a name or a count: rounded box, optional hairline and a rule bar on the left (Deep field) */
export function plate(ctx, T, x, y, w, h, a) {
  if (!(T.plate > 0.005)) return;
  ctx.globalAlpha = a * T.plate; ctx.fillStyle = T.plateColor || '#000'; rrect(ctx, x - w / 2, y - h / 2, w, h, T.plateRadius ?? 4);
  if (T.plateSoft > 0) { ctx.shadowColor = T.plateColor || '#000'; ctx.shadowBlur = T.plateSoft; }      // a soft edge: the plate's own colour feathered out
  ctx.fill(); if (T.plateSoft > 0) { ctx.shadowBlur = 0; ctx.shadowColor = 'transparent'; }
  if (T.plateLine > 0) { ctx.lineWidth = T.plateLine; ctx.strokeStyle = T.plateLineColor || '#fff'; ctx.stroke(); }
  if (T.plateRule > 0) { ctx.fillStyle = T.plateLineColor || '#fff'; ctx.fillRect(x - w / 2, y - h / 2, T.plateRule, h); }
  ctx.globalAlpha = 1;
}
/** lines of text centred on (x, y), with a halo when the layer has one */
export function textBlock(ctx, T, lines, x, y, size, a, colour) {
  const lh = size * (T.lineHeight || 1.25), y0 = y - (lines.length - 1) * lh / 2;
  if (T.halo > 0.05) { ctx.lineWidth = T.halo; ctx.strokeStyle = T.haloColor || '#000'; ctx.globalAlpha = a; lines.forEach((t, i) => ctx.strokeText(t, x, y0 + i * lh)); }
  ctx.globalAlpha = a; ctx.fillStyle = colour || T.color || '#fff'; lines.forEach((t, i) => ctx.fillText(t, x, y0 + i * lh));
  ctx.globalAlpha = 1;
}
/** a name (family, region, district) at (x, y): plate, lines, optional readout line under it; returns [w, h] drawn */
/** a name's plate size [w, h] at this size (padding in em when the layer gives padEm: [x, y]), without drawing it */
export function nameBox(ctx, T, stack, lines, size) {
  setFont(ctx, T, stack, size);
  const L = T.upper ? lines.map(t => t.toUpperCase()) : lines, lh = size * (T.lineHeight || 1.25); let tw = 0; for (const t of L) tw = Math.max(tw, mw(ctx, t));
  const px = T.padEm ? T.padEm[0] * size : (T.padX ?? 6), py = T.padEm ? T.padEm[1] * size : (T.padY ?? 3);
  ctx.letterSpacing = '0px';
  return [tw + 2 * px, L.length * lh + 2 * py];
}
export function drawName(ctx, T, stack, lines, x, y, size, a, colour, readout = null) {
  const [bw, bh] = nameBox(ctx, T, stack, lines, size); setFont(ctx, T, stack, size);
  const L = T.upper ? lines.map(t => t.toUpperCase()) : lines;
  const ro = readout && (T.readout || 0) > 0.01 ? T.readout : 0, rs = T.readoutSize || size * 0.75, extra = ro ? rs * 1.4 : 0;
  plate(ctx, T, x, y + extra / 2, bw, bh + extra, a);
  textBlock(ctx, T, L, x, y, size, a, colour);
  if (ro) { setFont(ctx, { ...T, weight: 400, tracking: 0.08 }, stack, rs); textBlock(ctx, { ...T, halo: T.halo }, [readout], x, y + bh / 2 + rs * 0.35, rs, a * ro, T.readoutColor || T.color); }
  ctx.letterSpacing = '0px';
  return [bw, bh + extra];
}

/** the count pill of a cell at (x, y), inner circumradius Ri (px); false when even the count does not fit the foot */
export function pill(ctx, CT, stack, n, x, y, Ri, colour) {
  const size = CT.size || 11, h = size * 1.2 + 2 * (CT.padY ?? 1.2), py = Ri * 0.66;
  if (h > Ri * 0.32 + 0.5) return false;
  ctx.font = `${CT.weight || 600} ${size}px ${stack}`; ctx.letterSpacing = '0px';
  const t = CT.format === 'short' ? shortCount(n) : n.toLocaleString('en-US'), room = 2 * hexHalf(py + h / 2, Ri) - 4;
  let tw = mw(ctx, t) + 2 * (CT.padX ?? 5);
  if (tw > room) tw = mw(ctx, t) + 2 * Math.min(2.5, CT.padX ?? 5);      // a tighter plate before leaving the count out
  if (tw > room) return false;
  plate(ctx, { ...CT, plateRadius: Math.min(CT.plateRadius ?? 8, h / 2) }, x, y + py, tw, h, CT.opacity);
  ctx.globalAlpha = CT.opacity; ctx.fillStyle = colour || CT.color || '#fff'; ctx.fillText(t, x, y + py + 0.5); ctx.globalAlpha = 1;
  return true;
}
export const pillFits = (CT, Ri) => (CT.size || 11) * 1.2 + 2 * (CT.padY ?? 1.2) <= Ri * 0.32 + 0.5;

// ---- a text cell's words -------------------------------------------------------------------------------------------------
const FUNC = new Set(['of', 'and', 'the', 'in', 'for', 'on', 'to', 'a', 'an', 'by', 'with', 'at', 'from', '&', 'ed.', 'eds', 'eds.', 'de', 'la', 'et']);
/** the key words of a label: from its first segment, the two longest words that are not function words, in their order */
export function keyWords(t, n = 2) {
  const seg = String(t || '').split(/\s+·\s+|:\s+|;\s+|,\s+/)[0];
  const w = seg.split(/\s+/).map(x => x.replace(/^[("'[]+|[,.;:)"'\]]+$/g, '')).filter(x => x && !FUNC.has(x.toLowerCase()));
  const keep = new Set(w.map((x, i) => [x.length, -i, i]).sort((a, b) => b[0] - a[0] || b[1] - a[1]).slice(0, n).map(a => a[2]));
  return w.filter((x, i) => keep.has(i)).join(' ');
}
function cutTo(ctx, s, room, wf = x => mw(ctx, x)) {
  if (wf(s) <= room) return s;
  let t = s; while (t.length > 1 && wf(t + '…') > room) t = t.slice(0, -1).replace(/[\s,;:·/(&-]+$/, '');
  return t.length > 1 ? t + '…' : '';
}
/** words inside a hexagon of circumradius R, centred on height yc, `pad` px from its edge, each line as wide as the
 *  hexagon at its narrower edge. The fewest lines (up to maxLines) that hold every word without breaking one; else the
 *  deepest block that fits, its last line cut with an ellipsis. Returns { lines: [[text, dy]], cut } or null. */
export function layoutWords(ctx, words, R, pad, yc, lh, maxLines, minRoom, wf = x => mw(ctx, x)) {
  const sp = wf(' ');
  let last = null;
  for (let n = 1; n <= maxLines; n++) {
    const top = yc - n * lh / 2, rooms = [];
    for (let i = 0; i < n; i++) rooms.push(2 * Math.min(hexHalf(top + i * lh, R), hexHalf(top + (i + 1) * lh, R)) - 2 * pad);
    if (rooms.some(r => r < minRoom)) break;
    const lines = []; let wi = 0, ok = true;
    for (let i = 0; i < n && wi < words.length; i++) {
      let line = '', lw = 0;
      while (wi < words.length) { const ww = wf(words[wi]), need = lw ? lw + sp + ww : ww; if (need <= rooms[i]) { line = lw ? line + ' ' + words[wi] : words[wi]; lw = need; wi++; } else break; }
      if (!lw) { ok = false; break; }
      lines.push(line);
    }
    last = { n, top, rooms };
    if (ok && wi >= words.length) return { lines: lines.map((t, i) => [t, top + (i + 0.5) * lh]), cut: false };
  }
  if (!last) return null;
  const { n, top, rooms } = last, lines = []; let wi = 0;
  for (let i = 0; i < n && wi < words.length; i++) {
    if (i === n - 1) { lines.push(cutTo(ctx, words.slice(wi).join(' '), rooms[i], wf)); wi = words.length; break; }
    let line = '', lw = 0;
    while (wi < words.length) { const ww = wf(words[wi]), need = lw ? lw + sp + ww : ww; if (need <= rooms[i]) { line = lw ? line + ' ' + words[wi] : words[wi]; lw = need; wi++; } else break; }
    if (!lw) { lines.push(cutTo(ctx, words[wi], rooms[i], wf)); wi = words.length; break; } else lines.push(line);
  }
  const out = lines.filter(Boolean).map((t, i) => [t, top + (i + 0.5) * lh]);
  return out.length ? { lines: out, cut: true } : null;
}
/** A text cell's label laid out for inner circumradius Ri: `content` 'key' (one line of key words) or 'full' (wrapped).
 *  Type size: the largest step from readingSize down to minSize at which the label fits uncut, else minSize cut with an
 *  ellipsis. So the type grows with the hexagon only until it fits at the reading size and then stays there. `from`:
 *  the size to try first (the last size used for this cell): the search steps up or down from it, which gives the same
 *  answer as a full search (a label that fits at one size fits at every smaller one) at a fraction of the cost. */
export function layoutLabel(ctx, CL, stack, text, Ri, content, opts = {}) {
  const pad = Math.max(3, Ri * 0.12), upper = CL.position === 'upper', up = opts.up || 0;
  // widths at any size from one measurement at 100 px (type scales linearly), so trying a size measures nothing new
  const ref = `${CL.weight || 600} 100px ${stack}`, wref = x => { const k = ref + '|' + x; let v = MW.get(k); if (v === undefined) { ctx.font = ref; ctx.letterSpacing = '0px'; v = ctx.measureText(x).width / 100; MW.set(k, v); } return v; };
  const kws = opts.kw || [keyWords(text, 2), keyWords(text, 1)], words = opts.words || String(text || '').split(/\s+/).filter(Boolean);
  const lay1 = size => {
    const lh = size * (CL.lineHeight || 1.18), wf = x => wref(x) * size;
    let yc = 0, maxL = Ri < 50 ? 3 : Ri < 90 ? 4 : 5;
    if (upper) { yc = -Ri * 0.42; maxL = 2; } else yc = -Ri * 0.1 * up;      // up: the count pill's arrival (0..1), the label moves up with it
    let lay = null;
    const keyed = () => { for (const kw of kws) { if (!kw) continue; const l = layoutWords(ctx, [kw], Ri, pad, yc, lh, 1, size * 2, wf); if (l && !l.cut) return l; } return null; };
    if (content === 'key') lay = keyed();
    else {
      lay = layoutWords(ctx, words, Ri, pad, yc, lh, maxL, size * 2.4, wf);
      // a label cut inside its first words reads worse than its key words: fall back to them
      if (lay?.cut && lay.lines.length <= 2 && lay.lines[lay.lines.length - 1][0].replace('…', '').trim().split(/\s+/).pop().length < 5) { lay = keyed(); if (lay) lay.fb = true; }
    }
    return lay && { ...lay, size, lh };
  };
  const top = CL.readingSize || 13, bottom = CL.minSize || top, step = CL.sizeStep || 0.5;
  const snap = z => Math.max(bottom, Math.min(top, Math.round(z / step) * step));
  // a whole label that fits uncut; a fall-back to key words is the last resort, never a reason to grow the type
  const fits = l => l && !l.cut && !l.fb;
  if (opts.from !== undefined && opts.maxMove !== undefined) {
    // continuing from the size this cell had at the previous zoom step: move at most maxMove (half a pixel per 1% of
    // zoom), so a label never jumps in size while you zoom; it settles on the size a full search gives within a few steps
    const lo = Math.max(bottom, snap(opts.from - opts.maxMove)), hi = Math.min(top, snap(opts.from + opts.maxMove));
    for (let z = hi; z >= lo - 1e-6; z -= step) { const l = lay1(z); if (fits(l)) return l; }
    return lay1(lo);
  }
  let z = snap(opts.from ?? top), lay = lay1(z);
  if (fits(lay)) { while (z + step <= top + 1e-6) { const up = lay1(z + step); if (!fits(up)) break; z += step; lay = up; } return lay; }
  while (z - step >= bottom - 1e-6) { z -= step; const dn = lay1(z); if (fits(dn)) return dn; }
  return lay1(bottom);
}
export { css };
