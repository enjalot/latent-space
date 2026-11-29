/** celltext: what a cell says about ITSELF. Cells that share a fine node share its name, so each also needs a line of
 *  its own. Two ways, both from the three preview titles that come with the cluster's preview pack (no extra request):
 *    shorten(title)            the cell's first preview title, cut at a natural break (colon, dash, bracket, comma) or a word
 *    distinctTerms(leaves, preview)   per cell, the word of its preview titles that fewest sibling cells (same fine node) also use
 *    monogram(name)            two initials, for a cell without an icon
 *    wordStart(snippet, opening)      a Wikipedia passage start that begins inside a word is moved to the next word */
const STOP = new Set('about after among based between from have into more over some study studies than that their these this those through under using with within without analysis approach effect effects case review research results method methods model models system systems list history'.split(' '));
export function shorten(title, max = 38) {
  let t = String(title || '').replace(/\s+/g, ' ').trim(); if (t.length <= max) return t;
  const cut = t.slice(0, max + 1).search(/\s*[:;(\[]|\s[-–—]\s|,\s/); if (cut >= 12) return t.slice(0, cut).trim();
  t = t.slice(0, max + 1); const sp = t.lastIndexOf(' '); return (sp > 12 ? t.slice(0, sp) : t.slice(0, max)).replace(/[\s,;:.\-–—/]+$/, '') + '…';
}
const words = lines => lines.join(' ').split(/[^\p{L}\p{N}'’-]+/u).filter(w => w.length >= 4 && !STOP.has(w.toLowerCase()));
export function distinctTerms(leaves, preview, nameOf) {
  const groups = new Map(), out = new Array(leaves.length).fill('');
  leaves.forEach((leaf, l) => { const k = leaf.fine ?? -1; (groups.get(k) || groups.set(k, []).get(k)).push(l); });
  for (const ls of groups.values()) {
    const df = new Map(), mine = ls.map(l => { const m = new Map(); for (const w of words(preview(l))) if (!m.has(w.toLowerCase())) m.set(w.toLowerCase(), w); for (const k of m.keys()) df.set(k, (df.get(k) || 0) + 1); return m; });
    const taken = new Set();
    ls.forEach((l, j) => { const inName = new Set(words([nameOf(l) || '']).map(w => w.toLowerCase())); let best = '', bs = Infinity;
      for (const [k, w] of mine[j]) { if (inName.has(k) || taken.has(k)) continue; const s = df.get(k) * 100 - Math.min(w.length, 12) - (/^\p{Lu}/u.test(w) ? 3 : 0); if (s < bs) { bs = s; best = w; } }
      if (best) taken.add(best.toLowerCase()); out[l] = best; });
  }
  return out;
}
export const monogram = name => { const w = String(name || '').split(/[^\p{L}\p{N}]+/u).filter(x => x && !/^(and|of|the|in|for|de|la)$/i.test(x)); return ((w[0]?.[0] || '') + (w[1]?.[0] || w[0]?.[1] || '')).toUpperCase(); };
export function wordStart(snippet, opening) {
  let s = String(snippet || ''); if (opening || !s) return s;
  if (/^[\p{Ll}\p{M}'’)\]\-–.,;:]/u.test(s)) { const sp = s.search(/\s/); if (sp > 0 && sp < 24) s = s.slice(sp + 1); }
  return '… ' + s.trimStart();
}
