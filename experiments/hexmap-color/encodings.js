/** encodings: how a cell's counts per group become what is drawn. Each encoding is a small object:
 *
 *    { id, name, kinds (scenario kinds it is for), params: { name: { label, options: [[value, label]], value } },
 *      carries: { channel: 'what it carries' }, sacrifices, note,
 *      colour(i, S, E) -> [r, g, b]      the cell's flat colour (E: the environment below)
 *      groupColour(g, S, E) -> [r, g, b] a group's colour (legend, isolation, readout, glyphs)
 *      legend: 'list' | 'grid' | 'wheel' | 'ramp',  overlay?(ctx, frame, S, E) }
 *
 *  E = { mode, pal (group colours, 0..255 rgb), P (params), iso (Set of groups or null), neutral(i), dim(i), cw (density
 *  0..1 per cell), w (zoom) }. Write a new one in a few dozen lines: start from `dominant` below, add it to ENCODINGS. */
import { lch, toLch, rgbToOklab, oklabToRgb, hexToRgb } from './colour.js';
import { smooth } from './base/keyframes.js';

// ---- the scenario, prepared per cell ------------------------------------------------------------------------------------
/** S: n, G, cnt (n x G, Float32), rest, sum (in groups), tot, dom (-1: none), share (dominant / in groups),
 *  cover (in groups / everything), stats. `bins` (overlay scenarios): the period columns kept by the filter. */
export function prepare(F, sc, raw, bins = null) {
  const n = F.n, G = sc.groups.length, cnt = new Float32Array(n * G), rest = new Float32Array(n);
  if (sc.kind === 'overlay') {
    const B = sc.bins.length;
    for (let i = 0; i < n; i++) for (let g = 0; g < G; g++) { let s = 0; for (let b = 0; b < B; b++) if (!bins || bins[b]) s += raw.counts[(i * G + g) * B + b]; cnt[i * G + g] = s; }
    // what the filter leaves out is the cell's "rest": cells outside the range drop to the ground
    for (let i = 0; i < n; i++) { let all = 0; for (let k = 0; k < G * B; k++) all += raw.counts[i * G * B + k]; let s = 0; for (let g = 0; g < G; g++) s += cnt[i * G + g]; rest[i] = all - s; }
  } else { cnt.set(raw.counts); rest.set(raw.rest); }
  const sum = new Float32Array(n), tot = new Float32Array(n), dom = new Int16Array(n), share = new Float32Array(n), cover = new Float32Array(n), ng = new Uint8Array(n);
  const gtot = new Float64Array(G);
  for (let i = 0; i < n; i++) {
    let s = 0, b = -1, bv = 0, k = 0;
    for (let g = 0; g < G; g++) { const v = cnt[i * G + g]; s += v; gtot[g] += v; if (v > 0) k++; if (v > bv) { bv = v; b = g; } }
    sum[i] = s; tot[i] = s + rest[i]; dom[i] = b; share[i] = s > 0 ? bv / s : 0; cover[i] = tot[i] > 0 ? s / tot[i] : 0; ng[i] = k;
  }
  const S = { n, G, cnt, rest, sum, tot, dom, share, cover, ng, gtot, sc };
  S.stats = summary(S);
  return S;
}

function summary(S) {
  const { n, G, ng, share, gtot, cover } = S; let empty = 0, pure = 0, mixed = 0, weak = 0, thin = 0;
  for (let i = 0; i < n; i++) { if (ng[i] === 0) empty++; else if (ng[i] === 1) pure++; else mixed++; if (ng[i] > 1 && share[i] < 0.5) weak++; if (ng[i] && cover[i] < 0.05) thin++; }
  const sizes = Array.from(gtot), all = sizes.reduce((a, b) => a + b, 0), nz = sizes.filter(v => v > 0);
  const med = (() => { const v = Array.from(ng).filter(x => x > 0).sort((a, b) => a - b); return v.length ? v[v.length >> 1] : 0; })();
  return { n, G, empty, pure, mixed, weak, thin, medGroups: med, skew: nz.length ? Math.max(...nz) / Math.min(...nz) : 0,
    largest: all ? Math.max(...sizes) / all : 0, smallest: all && nz.length ? Math.min(...nz) / all : 0, total: all, sizes };
}

// ---- shared colour rules ---------------------------------------------------------------------------------------------------
/** Lightness for density (bivariate and the lightness option): Deep field sparse = dim, dense = bright; Atlas sparse =
 *  pale (near the land), dense = deep. Hue and chroma are kept (chroma clipped to the gamut at that lightness). */
export const densityL = (mode, cw) => (mode === 'light' ? 0.92 - 0.46 * cw : 0.36 + 0.52 * cw);
export const withL = (c, L, cmul = 1) => { const [, C, h] = toLch(c); return lch(L, C * cmul, h); };
export const withC = (c, cmul) => { const [L, C, h] = toLch(c); return lch(L, C * cmul, h); };
export const mix = (a, b, t) => { const A = rgbToOklab(a), B = rgbToOklab(b); return oklabToRgb([A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t, A[2] + (B[2] - A[2]) * t]); };
/** how strongly a cell shows its groups at all: production's rule for "Light the additions" (lit by smoothstep of 2%
 *  to 20% of the cell; any arrival at least 0.55). Cells whose items are all in the groups get 1. */
export const strength = c => (c <= 0 ? 0 : Math.max(0.55, smooth(0.02, 0.2, c)));
/** purity of the dominant group as a 0..1 certainty: 0 when the top group holds under 35% of the cell, 1 from 90% */
export const purityT = s => smooth(0.35, 0.9, s);

/** the isolation every encoding shares: a legend entry (or a brushed range) is hovered or locked; cells show their
 *  share of those groups in the encoding's own colour for them, everything else drops to the quiet ground */
export function isolated(i, S, E, groupColour) {
  const { G, cnt, tot } = S; let s = 0, b = -1, bv = 0;
  for (const g of E.iso) { const v = cnt[i * G + g]; s += v; if (v > bv) { bv = v; b = g; } }
  if (b < 0) return E.dim(i);
  return mix(E.dim(i), groupColour(b, S, E), strength(tot[i] ? s / tot[i] : 0));
}

// ---- the encodings ------------------------------------------------------------------------------------------------------
const DENSITY = { label: 'Density', options: [['off', 'not in the fill'], ['lightness', 'lightness'], ['suppress', 'suppress sparse'], ['edge', 'frame brightness']], value: 'off' };
const SHARE = { label: 'Mixed cells', options: [['chroma', 'greyer when mixed'], ['none', 'full colour']], value: 'chroma' };

export const dominant = {
  id: 'dominant', name: 'Dominant group as hue', kinds: ['unordered', 'ordered', 'cyclic', 'overlay'],
  params: { palette: { label: 'Palette', options: 'categorical', value: 'optimised' }, share: SHARE, density: DENSITY },
  carries: { hue: 'which group holds most of the cell', chroma: 'how pure the cell is (greyer = mixed)', fill: 'cells with none of the groups: the quiet ground' },
  sacrifices: 'Every minority group in a cell is invisible; a cell that is 40/35/25 looks like one that is 100/0/0 except for a little grey.',
  note: 'The default of every categorical map. Reads well when cells are mostly pure (the added collections, fields of study at the scale of a region); misleads where cells are mixed, because the eye reads the territory of a colour as all of that group.',
  legend: 'list',
  groupColour: (g, S, E) => E.pal[g],
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    let c = E.pal[S.dom[i]];
    if (E.P.share === 'chroma') c = withC(c, 0.25 + 0.75 * purityT(S.share[i]));
    if (E.P.density === 'lightness') c = withL(c, densityL(E.mode, E.cw[i]));
    else if (E.P.density === 'suppress') { const u = Math.min(1, 0.25 + E.cw[i]); c = mix(E.neutral(i), c, u); }
    return mix(E.neutral(i), c, strength(S.cover[i]));
  },
};

export const bivariate = {
  id: 'bivariate', name: 'Bivariate: hue = group, lightness = density', kinds: ['unordered', 'ordered', 'cyclic', 'overlay'],
  params: { palette: { label: 'Palette', options: 'categorical', value: 'optimised' }, steps: { label: 'Lightness', options: [['5', 'five steps'], ['cont', 'continuous']], value: '5' } },
  carries: { hue: 'the dominant group', lightness: 'items per cell (the shared density scale), in five steps', chroma: 'nothing (as much as the lightness allows)' },
  sacrifices: 'Purity. And hue loses distinctness at both ends of the lightness range: dark cells of any hue look alike on Deep field, pale ones on Atlas. With ten groups x five steps the legend has fifty cells and nobody reads it; the realistic use is "which group, and is it dense" at a glance.',
  note: 'The classic bivariate map (hue for a category, lightness for a quantity: Bertin\'s value and colour variables together). Works when there are few groups (4 to 6) and the density steps are few; breaks past eight groups because hue differences shrink as lightness moves away from the middle.',
  legend: 'grid',
  groupColour: (g, S, E) => E.pal[g],
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    const cw = E.P.steps === 'cont' ? E.cw[i] : Math.min(4, Math.floor(E.cw[i] * 5)) / 4;
    return mix(E.neutral(i), withL(E.pal[S.dom[i]], densityL(E.mode, cw)), strength(S.cover[i]));
  },
};

/** Value-suppressing palette (Correll, Moritz and Heer 2018): as certainty falls, the palette collapses: colours of
 *  neighbouring values merge and lose chroma, so an uncertain cell cannot be read more precisely than it deserves. Here
 *  the certainty is the cell's purity times its density; ordered groups merge month -> quarter -> all (a tree, as in
 *  the paper's arc legend), unordered ones fade straight to the ground. */
export const vsup = {
  id: 'vsup', name: 'Value-suppressing (VSUP)', kinds: ['unordered', 'ordered', 'cyclic', 'overlay'],
  params: { palette: { label: 'Palette', options: 'auto', value: 'auto' }, by: { label: 'Certainty', options: [['both', 'purity x density'], ['purity', 'purity only'], ['density', 'density only']], value: 'both' } },
  carries: { hue: 'the group, only as precisely as the cell supports', chroma: 'certainty: pure and dense cells are saturated', lightness: 'certainty too (uncertain cells sink toward the ground)' },
  sacrifices: 'Exact group in mixed or sparse cells, on purpose. The map looks emptier: a thin sprinkle of a group is hidden, which is right for "where is it" and wrong for "where did anything arrive".',
  note: 'The answer to "density and hue fight for the fill": instead of giving density its own channel, let low density (and mixing) reduce what the colour claims. Three tiers: certain (full colour of the group), middle (the colour of its branch: the quarter for months, a muted version for unordered groups), low (the ground).',
  legend: 'arc',
  groupColour: (g, S, E) => E.pal[g],
  certainty(i, S, E) { const p = purityT(S.share[i]), d = smooth(0.1, 0.65, E.cw[i]); return E.P.by === 'purity' ? p : E.P.by === 'density' ? d : Math.min(p, d) ** 0.85; },
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    const u = vsup.certainty(i, S, E), g = S.dom[i], G = S.G, ordered = S.sc.kind !== 'unordered';
    let c;
    if (u > 0.66) c = E.pal[g];
    else if (u > 0.33) {
      if (ordered) { const q = Math.floor(g * 4 / G), lo = Math.round(q * G / 4), hi = Math.round((q + 1) * G / 4); let A = [0, 0, 0]; for (let k = lo; k < hi; k++) { const o = rgbToOklab(E.pal[k]); A = A.map((v, j) => v + o[j] / (hi - lo)); } c = withC(oklabToRgb(A), 0.75); }
      else c = withC(E.pal[g], 0.45);
      c = mix(E.neutral(i), c, 0.8);
    } else c = mix(E.neutral(i), withC(E.pal[g], 0.2), 0.3);
    return mix(E.neutral(i), c, strength(S.cover[i]));
  },
};

/** Ordered groups (months, periods): the cell's dominant step, or its mean position on the ordered scale (circular mean
 *  for a cycle) with the spread as chroma. */
export const months = {
  id: 'months', name: 'Ordered palette (months, periods)', kinds: ['ordered', 'cyclic'],
  params: { palette: { label: 'Palette', options: 'ordered', value: 'stepped' }, stat: { label: 'Cell shows', options: [['dominant', 'its largest month'], ['mean', 'its mean time']], value: 'dominant' }, density: DENSITY },
  carries: { hue: 'when (the dominant month, or the mean time of the cell)', chroma: 'with "mean time": how spread the cell is in time (grey = spread over many months)', fill: 'cells with nothing added: the quiet ground' },
  sacrifices: 'With the dominant month: minority months. With the mean: a cell with half January and half July shows April, a month it may not hold; the grey for spread is the only warning.',
  note: 'Twelve ordered classes are past what hue alone separates on small marks (see the evidence below); each palette chooses what to keep: order (sequential), the cycle (wheel), neighbour separation (stepped), or a two-level reading (quarters).',
  legend: 'wheel',
  groupColour: (g, S, E) => E.pal[g],
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    let c;
    if (E.P.stat === 'mean') {
      const G = S.G, cyc = S.sc.kind === 'cyclic'; let a = 0, b = 0, m = 0, s = 0;
      for (let g = 0; g < G; g++) { const v = S.cnt[i * G + g]; if (!v) continue; s += v; m += v * g; const t = 2 * Math.PI * g / G; a += v * Math.cos(t); b += v * Math.sin(t); }
      let pos, spread;
      if (cyc) { pos = ((Math.atan2(b, a) / (2 * Math.PI)) * G + G) % G; spread = 1 - Math.hypot(a, b) / s; }
      else { pos = m / s; let vv = 0; for (let g = 0; g < G; g++) vv += S.cnt[i * G + g] * (g - pos) ** 2; spread = Math.min(1, Math.sqrt(vv / s) / (G / 4)); }
      const g0 = Math.floor(pos) % G, g1 = cyc ? (g0 + 1) % G : Math.min(G - 1, g0 + 1), t = pos - Math.floor(pos);
      c = mix(E.pal[g0], E.pal[g1], t);
      c = withC(c, 1 - 0.85 * smooth(0.15, 0.7, spread));
    } else { c = E.pal[S.dom[i]]; }
    if (E.P.density === 'lightness') c = withL(c, densityL(E.mode, E.cw[i]));
    else if (E.P.density === 'suppress') c = mix(E.neutral(i), c, Math.min(1, 0.25 + E.cw[i]));
    return mix(E.neutral(i), c, strength(S.cover[i]));
  },
};

/** One subset against the rest: production's highlight, the baseline. Group 0 (or the isolated groups) lit in the
 *  mode's accent by its share of the cell; everything else dimmed. */
export const highlight = {
  id: 'highlight', name: 'Highlight (one subset, the baseline)', kinds: ['subset', 'unordered', 'ordered', 'cyclic', 'overlay'],
  params: { lit: { label: 'Lit group', options: 'groups', value: '0' }, density: { label: 'Density', options: [['off', 'not in the fill'], ['lightness', 'lightness of the lit colour']], value: 'off' } },
  carries: { 'accent colour': 'how much of the cell is in the subset (production rule: lit by 2% to 20%, any at all 0.55)', fill: 'everything else: the dimmed ground' },
  sacrifices: 'Everything but one group. Nothing is lost for the question "where is this subset".',
  note: 'Production\'s "Light the additions" and facet filter, unchanged: one hue, one question. The strongest encoding on this page by any measure; the others are judged against it.',
  legend: 'list',
  groupColour: (g, S, E) => E.accent,
  colour(i, S, E) {
    const g = +E.P.lit, s = S.tot[i] ? S.cnt[i * S.G + g] / S.tot[i] : 0;
    let lit = E.accent; if (E.P.density === 'lightness') lit = withL(lit, densityL(E.mode, E.cw[i]));
    return mix(E.dim(i), lit, strength(s));
  },
};

export const ENCODINGS = [dominant, months, bivariate, vsup, highlight];
export const byId = Object.fromEntries(ENCODINGS.map(e => [e.id, e]));
export { hexToRgb };
