/** Text layout on a font atlas: one line, word wrap with a line limit and an ellipsis, and fit-to-box.
 *  No three.js here; all lengths are in ems (multiply by the size you draw at). Text is put in composed form (NFC) first.
 *  A character the atlas lacks is drawn as the font's missing glyph (a white square) and counted in `missing`;
 *  combining marks that have no composed form are dropped. */

const MARK = /\p{M}/u;
export function applyCase(text, mode) { return mode === 'upper' ? text.toUpperCase() : mode === 'title' ? text.replace(/(^|[\s/(-])(\p{Ll})/gu, (m, a, b) => a + b.toUpperCase()) : text; }

/** @returns { cps, adv, width, missing }: per character its code point (after substitution) and advance incl. kerning and tracking */
export function shape(font, text, { tracking = 0, kerning = true } = {}) {
  const cps = [], adv = []; let prev = 0, width = 0, missing = 0;
  for (const ch of text.normalize('NFC')) {
    let cp = ch.codePointAt(0); if (cp === 0x0A || cp === 0x09 || cp === 0xA0) cp = 0x20; if (cp < 0x20 || MARK.test(ch)) continue;
    let g = font.glyphs.get(cp); if (!g) { g = font.missing; cp = g.cp; missing++; }
    if (kerning && prev && adv.length) { const k = font.kern.get(prev * 0x110000 + cp); if (k) { adv[adv.length - 1] += k; width += k; } }
    cps.push(cp); adv.push(g.advance + tracking); width += g.advance + tracking; prev = cp;
  }
  return { cps, adv, width: Math.max(0, width - (cps.length ? tracking : 0)), missing };
}
export const measure = (font, text, opts) => shape(font, text, opts).width;

/** Greedy word wrap. Breaks after spaces, hyphens and slashes; a word longer than a line is broken where it must be.
 *  With maxLines, the last line is cut and given an ellipsis so that it still fits.
 *  @returns { lines: [{ text, width }], truncated, shown (characters of the original that are drawn), missing } */
export function wrap(font, text, { maxWidth = Infinity, maxLines = Infinity, tracking = 0, kerning = true, ellipsis = '…' } = {}) {
  const o = { tracking, kerning }, words = [], joined = [];           // joined[i]: piece i continues the piece before it with no space
  for (const w of text.normalize('NFC').trim().split(/\s+/)) w.split(/(?<=[-/–—])(?=\S)/).filter(Boolean).forEach((p, j) => { words.push(p); joined.push(j > 0); });
  const glue = i => (joined[i] ? '' : ' ');
  const lines = []; let cur = '', curW = 0, i = 0, truncated = false;
  const fits = s => measure(font, s, o) <= maxWidth, space = font.space + tracking;
  const widths = words.map(w => measure(font, w, o));         // each piece is measured once; kerning across a space is nil
  while (i < words.length) {
    const g = cur ? glue(i) : '', w = curW + (g ? space : 0) + (cur ? tracking : 0) + widths[i];
    if (w <= maxWidth) { cur += g + words[i]; curW = w; i++; continue; }
    if (cur) { lines.push(cur); cur = ''; curW = 0; if (lines.length >= maxLines) break; continue; }
    // a single piece too long for a line: break it by characters
    const chars = [...words[i]]; let k = chars.length; while (k > 1 && !fits(chars.slice(0, k).join(''))) k--;
    lines.push(chars.slice(0, k).join('')); words[i] = chars.slice(k).join(''); widths[i] = measure(font, words[i], o); joined[i] = true; if (!words[i]) i++;
    if (lines.length >= maxLines) break;
  }
  if (cur && lines.length < maxLines) { lines.push(cur); cur = ''; }
  if (i < words.length || cur) {            // ran out of lines: end the last one with an ellipsis
    truncated = true; let last = lines.pop() ?? '';
    if (i < words.length) last = last + glue(i) + words[i];                 // let part of the next word show before the cut
    let chars = [...last]; while (chars.length > 1 && !fits(chars.join('').replace(/[\s,;:.(\-–—/]+$/u, '') + ellipsis)) chars.pop();
    lines.push(chars.join('').replace(/[\s,;:.(\-–—/]+$/u, '') + ellipsis);
  }
  let missing = 0; const out = lines.map(t => { const s = shape(font, t, o); missing += s.missing; return { text: t, width: s.width }; });
  const shown = truncated ? out.reduce((a, l) => a + [...l.text].length, 0) - 1 : [...text].length;
  return { lines: out, truncated, shown, missing };
}

/** The largest size at which the text fits a box, wrapping onto at most maxLines without breaking a word; at minSize it
 *  is cut with an ellipsis.
 *  Box and sizes are in the same units (world units, or pixels). A block of n lines is (n - 1) * lineHeight + capHeight
 *  + |descender| ems tall.  @returns { size, lines, truncated, shown, width, height (ems), missing } */
export function fitToBox(font, text, { width, height, maxLines = 3, minSize = 0, maxSize = Infinity, lineHeight = 1.18, tracking = 0, kerning = true, steps = 14 } = {}) {
  const tall = n => (n - 1) * lineHeight + font.capHeight - font.descender * .6;
  let top = Math.min(maxSize, height / tall(1)); const bottom = Math.max(minSize || top / 12, 1e-9);
  // never so large that a word has to be broken in the middle (unless even the smallest size cannot hold it)
  const widest = Math.max(...text.normalize('NFC').trim().split(/\s+/).flatMap(w => w.split(/(?<=[-/–—])(?=\S)/)).filter(Boolean).map(w => measure(font, w, { tracking, kerning })), 1e-6);
  if (width / widest >= bottom) top = Math.min(top, width / widest);
  let best = null;
  for (let s = 0; s <= steps; s++) {
    const size = top * Math.pow(bottom / top, s / steps); if (size < bottom * 0.999) break;
    const allowed = Math.max(1, Math.min(maxLines, Math.floor((height / size - font.capHeight + font.descender * .6) / lineHeight + 1 + 1e-6)));
    const w = wrap(font, text, { maxWidth: width / size, maxLines: allowed, tracking, kerning });
    best = { size, ...w, lineHeight }; if (!w.truncated) break;
  }
  best.width = Math.max(...best.lines.map(l => l.width), 0); best.height = tall(best.lines.length);
  return best;
}

/** Glyph positions for lines of text, about the block's centre (align 'center' | 'left' | 'right'; left and right are the
 *  edges of the widest line). y is the baseline of each glyph's line; the block is centred on cap height.
 *  @returns { n, x, y, id (Float arrays / indices into the font's glyph table), bounds: [x0, y0, x1, y1] } */
export function place(font, lines, { align = 'center', lineHeight = 1.18, tracking = 0, kerning = true } = {}) {
  const xs = [], ys = [], ids = []; const W = Math.max(...lines.map(l => l.width ?? measure(font, l.text ?? l, { tracking, kerning })), 0), n = lines.length;
  const H = (n - 1) * lineHeight + font.capHeight;
  lines.forEach((l, k) => {
    const s = shape(font, l.text ?? l, { tracking, kerning }); let pen = align === 'left' ? -W / 2 : align === 'right' ? W / 2 - s.width : -s.width / 2;
    const y = H / 2 - font.capHeight - k * lineHeight;
    s.cps.forEach((cp, i) => { const g = font.glyphs.get(cp); if (g.ink) { xs.push(pen); ys.push(y); ids.push(g.i); } pen += s.adv[i]; });
  });
  return { n: ids.length, x: xs, y: ys, id: ids, bounds: [-W / 2, -H / 2 + font.descender * .6, W / 2, H / 2], width: W, height: H };
}

/** wrap + place in one call: text in a column `maxWidth` ems wide */
export function layoutText(font, text, opts = {}) { const w = wrap(font, text, opts); return { ...place(font, w.lines, opts), lines: w.lines, truncated: w.truncated, shown: w.shown, missing: w.missing }; }
/** fit + place: the glyphs and the size to draw them at so the text fills a box of width x height */
export function layoutInBox(font, text, opts) { const f = fitToBox(font, text, opts); return { ...place(font, f.lines, { ...opts, lineHeight: f.lineHeight }), size: f.size, lines: f.lines, truncated: f.truncated, shown: f.shown, missing: f.missing }; }
/** grow a plate box around glyph bounds by a margin (ems) */
export const plateOf = (bounds, mx = 0.45, my = 0.38) => [bounds[0] - mx, bounds[1] - my, bounds[2] + mx, bounds[3] + my];
