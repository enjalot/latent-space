/** colour: OKLab / OKLCH (Ottosson 2020), colour difference, colour-vision simulation, and the palettes under study.
 *
 *  Difference: ΔE_OK = 100 x Euclidean distance in OKLab (so 1 is about one just-noticeable step for large patches;
 *  small marks need several times more: Stone, Szafir and Setlur 2014, Szafir 2018). CIEDE2000 is also given
 *  (de2000) for comparison with the first study's checks, which used it.
 *  Simulation: Machado, Oliveira and Fernandes 2009, severity 1 (dichromacy), applied in linear sRGB: the same
 *  matrices as the first study's page filter. */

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
/** relative luminance (WCAG) and contrast ratio */
export const luminance = c => { const [r, g, b] = c.map(lin); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
export const contrast = (p, q) => { const a = luminance(p), b = luminance(q); return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05); };

// CIEDE2000 (Sharma, Wu and Dalal 2005) on CIELAB D65
function rgbToLab(c) {
  const [r, g, b] = c.map(lin);
  const X = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, Y = 0.2126 * r + 0.7152 * g + 0.0722 * b, Z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883;
  const f = t => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116);
  return [116 * f(Y) - 16, 500 * (f(X) - f(Y)), 200 * (f(Y) - f(Z))];
}
export function de2000(p, q) {
  const [L1, a1, b1] = rgbToLab(p), [L2, a2, b2] = rgbToLab(q), d = Math.PI / 180;
  const C1 = Math.hypot(a1, b1), C2 = Math.hypot(a2, b2), Cm = (C1 + C2) / 2, G = 0.5 * (1 - Math.sqrt(Cm ** 7 / (Cm ** 7 + 25 ** 7)));
  const A1 = a1 * (1 + G), A2 = a2 * (1 + G), c1 = Math.hypot(A1, b1), c2 = Math.hypot(A2, b2);
  const h1 = (Math.atan2(b1, A1) / d + 360) % 360, h2 = (Math.atan2(b2, A2) / d + 360) % 360;
  const dL = L2 - L1, dC = c2 - c1; let dh = h2 - h1; if (c1 * c2 === 0) dh = 0; else if (dh > 180) dh -= 360; else if (dh < -180) dh += 360;
  const dH = 2 * Math.sqrt(c1 * c2) * Math.sin(dh * d / 2), Lm = (L1 + L2) / 2, cm = (c1 + c2) / 2;
  let hm = h1 + h2; if (c1 * c2 !== 0) { if (Math.abs(h1 - h2) > 180) hm += (hm < 360 ? 360 : -360); hm /= 2; }
  const T = 1 - 0.17 * Math.cos((hm - 30) * d) + 0.24 * Math.cos(2 * hm * d) + 0.32 * Math.cos((3 * hm + 6) * d) - 0.2 * Math.cos((4 * hm - 63) * d);
  const SL = 1 + 0.015 * (Lm - 50) ** 2 / Math.sqrt(20 + (Lm - 50) ** 2), SC = 1 + 0.045 * cm, SH = 1 + 0.015 * cm * T;
  const RT = -2 * Math.sqrt(cm ** 7 / (cm ** 7 + 25 ** 7)) * Math.sin(60 * Math.exp(-(((hm - 275) / 25) ** 2)) * d);
  return Math.sqrt((dL / SL) ** 2 + (dC / SC) ** 2 + (dH / SH) ** 2 + RT * (dC / SC) * (dH / SH));
}

// ---- colour-vision deficiency (Machado et al. 2009, severity 1, linear RGB) ------------------------------------------
export const CVD = {
  protan: [0.152286, 1.052583, -0.204868, 0.114503, 0.786281, 0.099216, -0.003882, -0.048116, 1.051998],
  deutan: [0.367322, 0.860646, -0.227968, 0.280085, 0.672501, 0.047413, -0.011820, 0.042940, 0.968881],
  tritan: [1.255528, -0.076749, -0.178779, -0.078411, 0.930809, 0.147602, 0.004733, 0.691367, 0.303900],
};
export function simulate(c, kind) {
  if (!kind || kind === 'none') return c;
  if (kind === 'grey') { const y = luminance(c); const v = unlin(y); return [v, v, v]; }
  const M = CVD[kind], [r, g, b] = c.map(lin);
  return [M[0] * r + M[1] * g + M[2] * b, M[3] * r + M[4] * g + M[5] * b, M[6] * r + M[7] * g + M[8] * b].map(v => unlin(Math.max(0, Math.min(1, v))));
}
export const SIMS = ['none', 'protan', 'deutan', 'tritan'];
/** the smallest pairwise ΔE_OK of a palette under a simulation, and the pair */
export function minPair(cols, sim = 'none') {
  const s = cols.map(c => simulate(c, sim)); let best = [Infinity, -1, -1];
  for (let i = 0; i < s.length; i++) for (let j = i + 1; j < s.length; j++) { const d = dE(s[i], s[j]); if (d < best[0]) best = [d, i, j]; }
  return best;
}

// ---- colour names (a small, honest table: the basic colour terms, by OKLCH hue sector) -----------------------------------
/** a plain name for a colour, for "is it named differently from its neighbours" (Heer and Stone 2012 argue that
 *  palettes whose colours get different names are easier to tell apart and to talk about). Coarse: hue sector,
 *  then lightness and chroma for brown, grey, pink, navy and olive. */
export function colourName(c) {
  const [L, C, h] = toLch(c);
  if (C < 0.03) return L > 0.88 ? 'white' : L < 0.28 ? 'black' : 'grey';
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
/** names are coarse hue sectors calibrated on the sRGB primaries in OKLCH (red 29, yellow 110, green 142, cyan 195,
 *  blue 264, magenta 328 degrees), with brown, olive, navy and pink by lightness: a heuristic, not a naming model */
export const NAME_COUNT = 14;

// ---- palettes ---------------------------------------------------------------------------------------------------------
/** Mode limits: on Deep field's near-black the colours sit between L 0.55 and 0.88 (dark enough to keep light text
 *  legible is not required of fills here: text sits on plates); on Atlas's pale land between 0.45 and 0.75. Both
 *  keep a ΔE_OK of 20 or more from the land and space colours, so no group reads as empty ground. Atlas tops out at
 *  0.75: above that a pale group colour (summer yellow) is confused with the pale sand ground (seen in the contact sheets). */
export const BAND = { dark: [0.56, 0.88], light: [0.45, 0.75] };

/** Tableau 10 (Tableau's 2016 default; the values published by Tableau) */
export const TABLEAU10 = ['#4e79a7', '#f28e2b', '#e15759', '#76b7b2', '#59a14f', '#edc948', '#b07aa1', '#ff9da7', '#9c755f', '#bab0ac'];
/** Okabe and Ito (2002), "Color Universal Design": eight colours chosen to stay distinct for dichromats (black kept
 *  out of a fill palette: it is the ground on Deep field; grey stands in for it) */
export const OKABE_ITO = ['#e69f00', '#56b4e9', '#009e73', '#f0e442', '#0072b2', '#d55e00', '#cc79a7', '#999999'];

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

/** Named hues: one basic colour name per group, in an order that puts the most different names first (red, blue,
 *  yellow-orange, green, purple, teal, brown, pink, grey, ...). Lightness alternates within the mode's band so
 *  neighbours in the list also differ in lightness. Beyond about ten groups there are no more basic names left. */
const NAMED = [['red', 27, 0.62, 0.19], ['blue', 255, 0.6, 0.16], ['yellow', 95, 0.86, 0.17], ['green', 145, 0.66, 0.17], ['purple', 305, 0.6, 0.16],
  ['orange', 55, 0.74, 0.17], ['teal', 195, 0.74, 0.11], ['brown', 50, 0.5, 0.09], ['pink', 350, 0.8, 0.11], ['grey', 0, 0.7, 0], ['lime', 125, 0.84, 0.17], ['navy', 265, 0.42, 0.12]];
export function named(n, mode) {
  const [L0, L1] = BAND[mode];
  return NAMED.slice(0, n).map(([, h, L, C]) => rgbToHex(lch(Math.max(L0 - 0.08, Math.min(L1 + 0.04, mode === 'light' ? L - 0.05 : L)), C, h)));
}
export const namedNames = n => NAMED.slice(0, n).map(a => a[0]);

/** Ordered palettes for twelve steps (months or periods). `cyclic`: does the last step meet the first. */
export const ORDERED = {
  seq: { name: 'Multi-hue sequential', note: 'Lightness rises steadily (on Atlas it falls: later = more ink) while the hue turns from blue through green to yellow, as viridis does (van der Walt and Smith 2015), in OKLCH. Order reads at a glance; neighbours differ by only ΔE about 6, below what a small hexagon can show, so it reads as "early or late", not "which month".' },
  cyclic: { name: 'Cyclic hue wheel', note: 'Twelve hues at equal steps of 30 degrees at one lightness and chroma: December meets January. Every month has a different hue name for about half of them, but with lightness constant it vanishes in greyscale, and protan and deutan vision fold the wheel so that pairs months apart collide.' },
  stepped: { name: 'Stepped hue, alternating lightness', note: 'The wheel, with odd months light and even months dark, so two neighbours in time always differ by lightness as well as by hue (a lightness step survives every colour-vision type). The price: lightness no longer means anything, and a dark month next to a light one can read as density.' },
  quarters: { name: 'Quarters as hue, months as lightness', note: 'Four hues (winter blue, spring green, summer yellow, autumn red) and three lightness steps inside each. Two levels to read: which quarter (hue, easy), then early, mid or late (lightness, harder on small hexagons). The four hues were chosen by an exhaustive search (every 15 degrees) for the largest worst pair across normal vision and the three simulations; the best found is about ΔE 4, against 1 for the obvious seasonal hues: still under the line, which is the point: twelve classes cannot be made safe by colour alone. On an ordered twelve-period scale the same idea gives four eras.' },
};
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

/** the categorical palettes on offer */
export const CATEGORICAL = {
  optimised: { name: 'Optimised in OKLab, one name each', note: 'Greedy farthest-point choice in OKLab with colour-vision simulation in the objective, and no two colours with the same basic name (while names last: about 11). Gives up a little worst-pair ΔE for colours people can name apart.' },
  maxmin: { name: 'Optimised in OKLab, ΔE only', note: 'The same optimiser without the naming rule. It wins on worst-pair ΔE by spending lightness inside one hue: three or four "oranges" (light, dark, dull) that measure apart but are called the same thing and get confused on a busy map.' },
  named: { name: 'One name per colour', note: 'One basic colour name per group (red, blue, yellow, green, purple, orange, teal, brown, pink, grey). Easy to talk about ("the brown ones"); smaller worst-pair ΔE than the optimised set.' },
  tableau: { name: 'Tableau 10', note: 'Tableau\'s default categorical palette (2016), for reference: designed for bars and lines, mid-light, not checked here against a black ground by its authors.' },
  okabe: { name: 'Okabe-Ito', note: 'Okabe and Ito\'s colour-universal-design set: eight colours meant to stay distinct for protan and deutan viewers. Only eight.' },
};
export function categorical(kind, n, mode, grounds) {
  if (kind === 'named') return named(Math.min(n, 12), mode);
  if (kind === 'tableau') return TABLEAU10.slice(0, n).concat(optimised(Math.max(0, n - 10), mode, grounds)).slice(0, n);
  if (kind === 'okabe') return OKABE_ITO.slice(0, n).concat(optimised(Math.max(0, n - 8), mode, grounds)).slice(0, n);
  if (kind === 'maxmin') return optimised(n, mode, grounds, false);
  return optimised(n, mode, grounds, true);
}
