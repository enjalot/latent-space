/** colour: the palette search for "Colour by" (sets), from the colour study (experiments/hexmap-color/colour.js, which
 *  has the evidence: ΔE matrices, colour-vision simulation, naming): OKLab / OKLCH (Ottosson 2020), the optimised
 *  categorical palette (greedy farthest point in OKLab with colour-vision simulation in the objective and one basic colour
 *  name per colour, inside the mode's lightness band, kept apart from the grounds) and the ordered "quarters" palette
 *  (four hues found by search, months or periods as lightness inside each). Added here: assigning the colours to groups so
 *  that the groups that touch most on the map get the most different colours (sets.json adjacency), and the tiers the
 *  value-suppressing fill uses. Deterministic: the same set and mode always get the same colours. Pure: runs in node. */
// ---- sRGB, linear, OKLab ------------------------------------------------------------------------------------------------
const lin = c => { c /= 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
const unlin = c => 255 * (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);
export const hexToRgb = h => { h = h.replace('#', ''); if (h.length === 3) h = h.split('').map(c => c + c).join(''); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16)); };
export const rgbToHex = c => '#' + c.map(x => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, '0')).join('');
export function linToOklab([r, g, b]) {
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s];
}
export function oklabToLin([L, a, b]) {
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3;
  return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s];
}
export const rgbToOklab = c => linToOklab(c.map(lin));
export const oklabToRgb = lab => oklabToLin(lab).map(unlin);
export const inGamut = lab => oklabToLin(lab).every(v => v >= -0.0005 && v <= 1.0005);
/** OKLCH (L 0..1, C, h degrees) to 0..255 rgb; chroma is reduced until the colour is inside sRGB (hue and L kept) */
export function lch(L, C, h) {
  const r = h * Math.PI / 180; let c = C;
  for (let i = 0; i < 24; i++) { const lab = [L, c * Math.cos(r), c * Math.sin(r)]; if (inGamut(lab)) return oklabToRgb(lab); c *= 0.9; }
  return oklabToRgb([L, 0, 0]);
}
export const toLch = rgb => { const [L, a, b] = rgbToOklab(rgb); return [L, Math.hypot(a, b), (Math.atan2(b, a) * 180 / Math.PI + 360) % 360]; };
export const dE = (p, q) => { const A = rgbToOklab(p), B = rgbToOklab(q); return 100 * Math.hypot(A[0] - B[0], A[1] - B[1], A[2] - B[2]); };

// ---- colour-vision deficiency (Machado et al. 2009, severity 1, linear RGB) ------------------------------------------
export const CVD = {
  protan: [0.152286, 1.052583, -0.204868, 0.114503, 0.786281, 0.099216, -0.003882, -0.048116, 1.051998],
  deutan: [0.367322, 0.860646, -0.227968, 0.280085, 0.672501, 0.047413, -0.011820, 0.042940, 0.968881],
  tritan: [1.255528, -0.076749, -0.178779, -0.078411, 0.930809, 0.147602, 0.004733, 0.691367, 0.303900],
};
export const luminance = c => { const [r, g, b] = c.map(lin); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
export function simulate(c, kind) {
  if (!kind || kind === 'none') return c;
  if (kind === 'grey') { const v = unlin(luminance(c)); return [v, v, v]; }
  const M = CVD[kind], [r, g, b] = c.map(lin);
  return [M[0] * r + M[1] * g + M[2] * b, M[3] * r + M[4] * g + M[5] * b, M[6] * r + M[7] * g + M[8] * b].map(v => unlin(Math.max(0, Math.min(1, v))));
}

// ---- colour names (a small, honest table: the basic colour terms, by OKLCH hue sector) -----------------------------------
/** a plain name for a colour, for "is it named differently from its neighbours" (Heer and Stone 2012 argue that
 *  palettes whose colours get different names are easier to tell apart and to talk about). Coarse: hue sector,
 *  then lightness and chroma for brown, grey, pink, navy and olive. */
export function colourName(c) {
  const [L, C, h] = toLch(c);
  if (C < 0.03) return L > 0.88 ? 'white' : L < 0.28 ? 'black' : 'gray';
  if (h >= 30 && h < 85 && L < 0.6) return 'brown';
  if (h >= 85 && h < 130 && L < 0.62) return 'olive';
  if (h >= 345 || h < 40) return L > 0.78 && C < 0.14 ? 'pink' : 'red';
  if (h < 80) return L > 0.84 && C < 0.12 ? 'pink' : 'orange';
  if (h < 118) return 'yellow';
  if (h < 136) return 'lime';
  if (h < 170) return 'green';
  if (h < 215) return 'teal';
  if (h < 282) return L < 0.46 ? 'navy' : 'blue';
  if (h < 316) return 'violet';
  return L > 0.75 ? 'pink' : 'magenta';
}

export const BAND = { dark: [0.56, 0.88], light: [0.45, 0.75] };


const cache = new Map();
/** A categorical palette of n colours optimised in OKLab for the mode: greedy farthest-point selection over in-gamut
 *  OKLCH candidates inside the mode's lightness band (chroma 0.07 to 0.2), maximising the smallest pairwise ΔE_OK
 *  across normal vision and the three simulations (protan and deutan weighted 1, tritan 0.7), and at least 18 from
 *  the ground; then 400 rounds of swap refinement. The same idea as Colorgorical (Gramazio, Laidlaw and Schloss 2017)
 *  and Glasbey et al. (2007) in its simplest form: no preference or naming terms, only discriminability. */
export function optimised(n, mode, grounds, names = true) {
  const key = `opt|${n}|${mode}|${grounds.join()}|${names}`; if (cache.has(key)) return cache.get(key);
  const [L0, L1] = BAND[mode], cand = [];
  for (let L = L0; L <= L1 + 1e-6; L += 0.04) for (let C = 0.07; C <= 0.201; C += 0.035) for (let h = 0; h < 360; h += 9) {
    const lab = [L, C * Math.cos(h * Math.PI / 180), C * Math.sin(h * Math.PI / 180)]; if (!inGamut(lab)) continue;
    const rgb = oklabToRgb(lab); cand.push(rgb);
  }
  const G = grounds.map(hexToRgb), sims = ['none', 'protan', 'deutan', 'tritan'], wt = [1, 1, 1, 0.7];
  const S = cand.map(c => sims.map(s => rgbToOklab(simulate(c, s))));
  const okGround = cand.map(c => G.every(g => dE(c, g) >= 18));
  const dist = (i, j) => { let m = Infinity; for (let s = 0; s < 4; s++) { const a = S[i][s], b = S[j][s]; m = Math.min(m, 100 * Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) / wt[s]); } return m; };
  const ids = cand.map((_, i) => i).filter(i => okGround[i]), nm = cand.map(colourName);
  // with names on: a candidate may not share its basic name with one already chosen (while names last)
  const nameOk = (P, i, skip = -1) => !names || n > 11 && P.length >= 11 || !P.some((j, a) => a !== skip && nm[j] === nm[i]);
  // start from the most chromatic candidate nearest orange (a stable, deterministic seed), then farthest point
  let pick = [ids.reduce((b, i) => (Math.abs(toLch(cand[i])[2] - 55) < Math.abs(toLch(cand[b])[2] - 55) ? i : b), ids[0])];
  while (pick.length < n) { let best = -1, bd = -1; for (const i of ids) { if (pick.includes(i) || !nameOk(pick, i)) continue; const d = Math.min(...pick.map(j => dist(i, j))); if (d > bd) { bd = d; best = i; } } pick.push(best); }
  const score = P => { let m = Infinity; for (let a = 0; a < P.length; a++) for (let b = a + 1; b < P.length; b++) m = Math.min(m, dist(P[a], P[b])); return m; };
  let cur = score(pick), seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let it = 0; it < 400; it++) { const a = Math.floor(rnd() * n), c = ids[Math.floor(rnd() * ids.length)]; if (pick.includes(c) || !nameOk(pick, c, a)) continue; const t = pick.slice(); t[a] = c; const s = score(t); if (s > cur) { pick = t; cur = s; } }
  // order around the hue circle, so a legend reads as a spectrum and not at random
  const out = pick.map(i => cand[i]).sort((p, q) => toLch(p)[2] - toLch(q)[2]).map(rgbToHex);
  cache.set(key, out); return out;
}


export function ordered(kind, n, mode, cyclic) {
  const [L0, L1] = BAND[mode], out = [];
  for (let i = 0; i < n; i++) {
    const t = i / (n - 1);
    if (kind === 'seq') { const L = mode === 'light' ? L1 - (L1 - L0 - 0.04) * t : L0 - 0.06 + (L1 - L0 + 0.06) * t; out.push(lch(L, 0.09 + 0.06 * Math.sin(Math.PI * t * 0.9), 265 - 170 * t)); }
    else if (kind === 'cyclic') out.push(lch((L0 + L1) / 2 + 0.02, 0.13, (i * 360 / n + 25) % 360));
    else if (kind === 'stepped') out.push(lch(i % 2 ? L0 + 0.02 : L1 - 0.03, i % 2 ? 0.15 : 0.12, (i * 360 / n + 25) % 360));
    else if (kind === 'quarters') {
      const q = Math.floor(i * 4 / n), j = i - Math.round(q * n / 4), m = Math.round((q + 1) * n / 4) - Math.round(q * n / 4);
      // quarter hues found by search (q.mjs in the study notes): the four hues that, with three lightness steps each,
      // keep the worst pair largest across normal vision and the three simulations; they happen to keep the seasons
      const hue = (mode === 'light' ? [285, 180, 90, 15] : [270, 150, 105, 0])[q];
      const steps = m <= 1 ? [0.5] : Array.from({ length: m }, (_, s) => s / (m - 1));
      const u = steps[j] ?? 0.5, L = mode === 'light' ? L1 - (L1 - L0) * u : L0 + (L1 - L0) * u;
      out.push(lch(L, 0.14, hue));
    }
  }
  return out.map(rgbToHex);
}


/** the twelve calendar months: the quarters' hues, a month's place in its quarter as one of three lightness steps, in a
 *  narrower band than ordered sets get, so every month keeps colour (chroma 0.10 or more) on its mode's field: the
 *  lightest steps of the full band went nearly white on Deep field (March 0.05, December 0.07) */
export function monthColours(mode) {
  const L = mode === 'light' ? [0.47, 0.60, 0.72] : [0.58, 0.68, 0.78], hue = mode === 'light' ? [285, 180, 90, 15] : [270, 150, 105, 0];
  return Array.from({ length: 12 }, (_, m) => rgbToHex(lch(L[m % 3], 0.14, hue[m / 3 | 0])));
}

// ---- what the page adds -------------------------------------------------------------------------------------------------
export const withC = (c, cmul) => { const [L, C, h] = toLch(c); return lch(L, C * cmul, h); };
export const mixOk = (a, b, t) => { const A = rgbToOklab(a), B = rgbToOklab(b); return oklabToRgb([A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t, A[2] + (B[2] - A[2]) * t]); };
/** the palette of a set for a mode: { hex, rgb, mid, low } per group, in group order. Unordered sets: the optimised
 *  palette, permuted so that heavily adjacent groups (adjacency, G x G neighbouring cell pairs) get distant colours;
 *  `other` groups a quiet grey. Ordered sets: quarters. mid / low: the value-suppressing tiers (VSUP, Correll et al.
 *  2018): the branch colour (an ordered set's quarter mean; an unordered group's colour at 45% chroma) and 20% chroma. */
export function setPalette(set, mode, grounds, adjacency = null) {
  const G = set.groups.length, other = set.groups.map(g => !!g.other), n = G - other.filter(Boolean).length;
  let cols; const cal = set.dates ? set.dates.map(d => { const m = /^\d{4}-(\d\d)$/.exec(d || ''); return m ? +m[1] - 1 : -1; }) : null;
  // a timeline (groups are calendar months, set.dates 'YYYY-MM'): the quarters by the calendar, a hue per quarter and its
  // three months as three lightness steps, so a month keeps its colour as months are added (eleven months: the fourth
  // quarter has its first two steps); groups without a month (the base) are the ground
  if (cal) { const lc = monthColours(mode).map(hexToRgb), grey = mode === 'light' ? lch(0.62, 0, 0) : lch(0.7, 0, 0); cols = cal.map(m => (m >= 0 ? lc[m] : grey)); }
  else if (set.ordered) cols = ordered('quarters', G, mode, false).map(hexToRgb);
  else {
    const base = optimised(Math.max(1, n), mode, grounds, true).map(hexToRgb), ids = set.groups.map((g, i) => i).filter(i => !other[i]);
    // assignment: start in palette order, then swaps (a fixed sequence) that raise the sum of adjacency x min(ΔE, 40)
    let perm = ids.map((_, k) => k);
    if (adjacency && ids.length > 2) {
      const W = (a, b) => (adjacency[ids[a] * G + ids[b]] || 0) + (adjacency[ids[b] * G + ids[a]] || 0), D = base.map(p => base.map(q => Math.min(40, dE(p, q))));
      const score = P => { let s = 0; for (let a = 0; a < P.length; a++) for (let b = a + 1; b < P.length; b++) s += W(a, b) * D[P[a]][P[b]]; return s; };
      let cur = score(perm), seed = 11; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
      for (let it = 0; it < 3000; it++) { const a = Math.floor(rnd() * perm.length), b = Math.floor(rnd() * perm.length); if (a === b) continue; const t = perm.slice(); [t[a], t[b]] = [t[b], t[a]]; const s = score(t); if (s > cur) { perm = t; cur = s; } }
    }
    cols = Array(G); ids.forEach((g, k) => { cols[g] = base[perm[k]]; });
    const grey = mode === 'light' ? lch(0.62, 0, 0) : lch(0.7, 0, 0);
    for (let g = 0; g < G; g++) if (other[g]) cols[g] = grey;
  }
  const mid = cols.map((c, g) => {
    if (!set.ordered && !cal) return withC(c, 0.45);
    const ks = cal ? (cal[g] < 0 ? [g] : cal.map((m, k) => (m >= 0 && (m / 3 | 0) === (cal[g] / 3 | 0) ? k : -1)).filter(k => k >= 0)) : (() => { const q = Math.floor(g * 4 / G), lo = Math.round(q * G / 4), hi = Math.max(lo + 1, Math.round((q + 1) * G / 4)); return Array.from({ length: hi - lo }, (_, k) => lo + k); })();
    let A = [0, 0, 0]; for (const k of ks) { const o = rgbToOklab(cols[k]); A = A.map((v, j) => v + o[j] / ks.length); }
    return withC(oklabToRgb(A), 0.75);
  });
  const low = cols.map(c => withC(c, 0.2)), r = c => c.map(v => Math.max(0, Math.min(255, Math.round(v))));
  return { rgb: cols.map(r), hex: cols.map(c => rgbToHex(c)), mid: mid.map(r), low: low.map(r), names: cols.map(colourName) };
}
