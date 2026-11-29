/** world (text worlds): loads a flat text world bundle (format: /data2/hunt-lab/text/worlds/WORLD-FORMAT.md) and its
 *  sidecars (shells, placeholder hulls, names). A text world has no pictures: `thumbs: null`, no atlases, no mosaics,
 *  no thumbnail refs. Colour stands in for them: OpenAlex by the majority field of a cluster (or by its domain, four
 *  colours), Wikipedia one colour. Owns the bundle fetches and the names; text (titles, passages) is textsource.js. */
import * as THREE from 'three';
import { wrapAtlas } from 'shared/thumb-atlas.js';
import { fetchGz } from './tiles.js';

export const TEXT_ROOT = '/hunt-lab/data/text/';
export const DATA_ROOT = TEXT_ROOT + 'worlds/';
export const AUX_ROOT = DATA_ROOT + 'proto-aux/';
export const BUNDLES = {
  'world-openalex-v1': 'OpenAlex · 18,273,675 works · 1,662 clusters in 139 regions · about 75 works per cell',
  'world-wikipedia-v1': 'Wikipedia · 4,000,000 passages (a sample of 41,969,857) · 1,852 clusters in 143 regions · about 75 passages per cell',
};
export const BUNDLE_SHORT = { 'world-openalex-v1': 'OpenAlex', 'world-wikipedia-v1': 'Wikipedia' };
export const bundleOf = name => name;
const NOUN = { openalex: ['work', 'works'], wikipedia: ['passage', 'passages'] };

export async function loadWorld(name) {
  const base = `${DATA_ROOT}${name}/`;
  const res = await fetchGz(base + 'top.json');
  if (!res.ok) throw new Error(`top.json: HTTP ${res.status}`);
  const top = await res.json();
  const clusters = top.clusters, containers = top.containers || [];
  const byId = new Map(clusters.map((c, i) => [c.id, i]));
  let lo = Infinity, hi = -Infinity;
  for (const c of clusters) { const l = Math.log10(Math.max(1, c.count)); lo = Math.min(lo, l); hi = Math.max(hi, l); }
  clusters.forEach((c, i) => {
    c.index = i; c.linear = new THREE.Color(c.color).toArray();
    c.fullness = (Math.log10(Math.max(1, c.count)) - lo) / Math.max(1e-6, hi - lo);
    c.p = new THREE.Vector3(...c.pos);
    c.long = (c.labels || []).filter((l, k, a) => l && a.indexOf(l) === k).join(' · ');       // until real names arrive: its three commonest labels
    c.region = containers[c.container] || null;
    c.iconKey = c.id;                              // the icons track's pick for this cluster (by hierarchy sub id)
  });
  const nn = clusters.map(c => { let d = Infinity; for (const o of clusters) if (o !== c) d = Math.min(d, c.p.distanceTo(o.p)); return d; }).sort((a, b) => a - b);
  const noun = NOUN[top.dataset] || ['item', 'items'];
  return {
    name, base, top, clusters, containers, dataset: top.dataset, noun, kinds: { cluster: clusters.length, mote: 0 }, count: clusters.length, step: nn[nn.length >> 1],
    nameSource: 'placeholder names from labels (worlds track)',
    byId: id => clusters[byId.get(id)],
    kin: (a, b) => a.neighbours.includes(b.id) || b.neighbours.includes(a.id),
  };
}

/** The shared shape code samples a picture atlas; a text world gives it one grey texel and paints every face its
 *  cluster's colour instead (uPaint = 1 in top.js). */
export function flatAtlas(world) {
  const tex = new THREE.DataTexture(new Uint8Array([128, 128, 128, 255]), 1, 1); tex.colorSpace = THREE.SRGBColorSpace; tex.needsUpdate = true;
  const atlas = wrapAtlas(tex, { width: 1, height: 1, blockPx: 1, cols: 1, n: 1, faces: 1, ids: world.clusters.map(c => String(c.id)), colors: world.clusters.map(c => c.linear) });
  atlas.firstBlock = () => 0; return atlas;
}

/** Interior of a cluster: its leaves (cells) and its rows. No atlas pages. */
export async function loadInterior(world, c) {
  const bytes = { meta: 0, bin: 0 };
  const [meta, buf] = await Promise.all([
    fetch(world.base + c.interior.meta).then(r => { if (!r.ok) throw new Error(`interior json: HTTP ${r.status}`); return r.text(); }).then(t => { bytes.meta = t.length; return JSON.parse(t); }),
    fetch(world.base + c.interior.bin).then(r => { if (!r.ok) throw new Error(`interior bin: HTTP ${r.status}`); return r.arrayBuffer(); }),
  ]);
  bytes.bin = buf.byteLength;
  const n = meta.count;
  return { meta, n, bytes, rows: new Uint32Array(buf, 0, n), xyz: new Int16Array(buf, n * 4, n * 3) };
}

export const MAP_ROOT = AUX_ROOT + 'map/';
/** Placeholder hulls per cluster (position and core radius), in top.json order. */
export async function loadHulls(world) {
  const res = await fetchGz(`${MAP_ROOT}${world.name}/hulls.json`);
  if (!res.ok) throw new Error(`hulls.json: HTTP ${res.status}`);
  const j = await res.json(); world.hulls = j.hulls; world.hullStats = j.stats; return j;
}
const bin = async url => { const r = await fetchGz(url); if (!r.ok) throw new Error(`${url.split('/').pop()}: HTTP ${r.status}`); return r.arrayBuffer(); };

// ---- colour: few colours. OpenAlex's 26 fields fall into its four domains; a field colour is a shade of its domain's hue.
const DOMAIN = { physical: '#7fb2d9', life: '#9bc27a', health: '#d97a6c', social: '#e8a35c' }, MONO = '#f2b66a';
const DOMAIN_OF = {
  'Agricultural and Biological Sciences': 'life', 'Biochemistry, Genetics and Molecular Biology': 'life', 'Immunology and Microbiology': 'life', 'Neuroscience': 'life', 'Pharmacology, Toxicology and Pharmaceutics': 'life',
  'Arts and Humanities': 'social', 'Business, Management and Accounting': 'social', 'Decision Sciences': 'social', 'Economics, Econometrics and Finance': 'social', 'Psychology': 'social', 'Social Sciences': 'social',
  'Chemical Engineering': 'physical', 'Chemistry': 'physical', 'Computer Science': 'physical', 'Earth and Planetary Sciences': 'physical', 'Energy': 'physical', 'Engineering': 'physical', 'Environmental Science': 'physical', 'Materials Science': 'physical', 'Mathematics': 'physical', 'Physics and Astronomy': 'physical',
  'Medicine': 'health', 'Nursing': 'health', 'Veterinary': 'health', 'Dentistry': 'health', 'Health Professions': 'health',
};
export const DOMAIN_NAMES = { physical: 'Physical sciences', life: 'Life sciences', health: 'Health sciences', social: 'Social sciences' };
/** colour (linear RGB array) of an OpenAlex field id under a palette mode: 'domain' (4 colours), 'field' (26: shades of the 4), 'mono' */
export function fieldColour(world, field, mode) {
  const names = world.top.labelNames?.field; if (!names || mode === 'mono') return new THREE.Color(MONO).toArray();
  world.fieldCache ||= {}; const key = mode + field; if (world.fieldCache[key]) return world.fieldCache[key];
  const dom = DOMAIN_OF[names[field]] || 'social', col = new THREE.Color(DOMAIN[dom]);
  if (mode === 'field') { const sibs = names.filter(n => (DOMAIN_OF[n] || 'social') === dom), k = sibs.indexOf(names[field]), t = sibs.length > 1 ? k / (sibs.length - 1) : 0.5, hsl = {}; col.getHSL(hsl);
    col.setHSL((hsl.h + (t - 0.5) * 0.09 + 1) % 1, Math.min(1, hsl.s * (0.75 + 0.5 * t)), hsl.l * (0.72 + 0.5 * (1 - t))); }
  return world.fieldCache[key] = col.toArray();
}
export const domainOf = (world, field) => DOMAIN_OF[world.top.labelNames?.field?.[field]] || null;
/** Linear RGB per cluster (top.json order). */
export function palette(world, mode, tint = true) {
  if (world.dataset !== 'openalex') mode = 'mono';
  // regions: every cluster of a region takes the same one of three quiet shades of its colour, so a region reads as a
  // patch without a new hue (neighbouring regions can share a shade: it is a hint, not a map colouring)
  return world.clusters.map(c => { const col = fieldColour(world, c.field, mode), k = tint ? [0.74, 1, 1.24][(c.container * 7 + (c.container >> 2)) % 3] : 1; return col.map(v => Math.min(1, v * k)); });
}
/** the legend of the palette in use: [[css colour, name], ...] */
export function legend(world, mode) {
  if (world.dataset !== 'openalex' || mode === 'mono') return [];
  return Object.entries(DOMAIN).map(([k, v]) => [v, DOMAIN_NAMES[k]]);
}

/** Names. First the worlds track's placeholders (proto-aux/names: majority labels / commonest article), then, when the
 *  naming track has published them, its names per level (short name for signs, long line for the tag under the ship). */
export async function loadNames(world) {
  const res = await fetchGz(`${AUX_ROOT}names/${world.name}/names.json`);
  if (!res.ok) throw new Error(`names.json: HTTP ${res.status}`);
  const j = await res.json(); world.names = j;
  world.clusters.forEach((c, i) => { const rec = j.clusters[i]; if (rec?.name) c.label = rec.name; c.blurb = rec?.description || ''; });
  // the naming track's names (repacked by build_names.py): [name, long line, key terms] per region and per cluster, by hierarchy id
  const real = await fetchGz(`${TEXT_ROOT}proto/names/${world.name}.json`).then(r => (r.ok ? r.json() : null), () => null);
  if (!real) { console.warn('real names unavailable: placeholder names from labels'); return; }
  world.containers.forEach((g, i) => { const n = real.top[i]; if (n?.[0]) { g.label = n[0]; g.long = n[1]; g.terms = n[2]; } });
  world.clusters.forEach(c => { const n = real.sub[c.id]; if (n?.[0]) { c.label = n[0]; c.long = n[1]; c.terms = n[2]; } });
  world.nameSource = 'names by the naming track';
}

/** Voxel shapes and the cuboid shrink-wrap shells (build_shapes.py, build_hull.py, run by the worlds track). */
export async function loadShapes(world) {
  const base = `${AUX_ROOT}shapes/${world.name}/`;
  const [j, b, j2, b2] = await Promise.all([fetchGz(base + 'shapes.json').then(r => { if (!r.ok) throw new Error(`shapes.json: HTTP ${r.status}`); return r.json(); }), bin(base + 'shapes.bin'),
    fetchGz(base + 'wrap2.json').then(r => { if (!r.ok) throw new Error(`wrap2.json: HTTP ${r.status}`); return r.json(); }), bin(base + 'wrap2.bin')]);
  const all = new Uint8Array(b);
  world.shapes = j.clusters.map(c => ({ g: c.g, cells: all.subarray(c.off * 4, (c.off + c.n) * 4) }));
  // per cluster a TIGHT shell, drawn from outside (its outward faces lie on the cluster's cubes), and as `room` the shell you are in once breached, two cubes off
  const w2 = new Uint8Array(b2), cut = r => w2.subarray(r.off * 4, (r.off + r.n) * 4);
  world.wraps = j2.clusters.map(c => ({ g: c.t.G, pad: c.t.pad, leaves: c.n, inner: c.g / c.t.G, cells: cut(c.t), room: { g: c.r.G, pad: c.r.pad, cells: cut(c.r) } })); world.wrapRoom = j2.room;
}
