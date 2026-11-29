// The prototype's spaced layout for a text world, computed once here instead of in the page.
//   node layout.mjs <bundle>      (source the nvm script first: `nvm` in configs/text.toml)
// The worlds root is TEXT_WORLDS, else `worlds` in configs/text.toml (read through pipeline/textsettings.py).
// Imports visualizer/world3d/spacing.js unchanged and builds the items exactly as visualizer/world3d/top.js itemOf does for
// shape = wrap, sizing = population, size = 1, spread = 260, layout = spaced (start from the map places), then
// spaceItems(mode cartogram, gap 1.3, expand 1). Writes top.json `tilesLayout` (the key top.js reads) and top.json.gz.
import fs from 'node:fs'; import zlib from 'node:zlib'; import path from 'node:path'; import { fileURLToPath, pathToFileURL } from 'node:url'; import { execFileSync } from 'node:child_process';
const here = path.dirname(fileURLToPath(import.meta.url)), bundle = process.argv[2];
const ROOT = process.env.TEXT_WORLDS || execFileSync('python3', [path.join(here, '../textsettings.py'), 'get', 'worlds'], { encoding: 'utf8' }).trim();
const { spaceItems } = await import(pathToFileURL(path.join(here, '../../visualizer/world3d/spacing.js')).href);
const topPath = `${ROOT}/${bundle}/top.json`, top = JSON.parse(fs.readFileSync(topPath)), aux = `${ROOT}/proto-aux/`;
const hulls = JSON.parse(fs.readFileSync(`${aux}map/${bundle}/hulls.json`)).hulls, j2 = JSON.parse(fs.readFileSync(`${aux}shapes/${bundle}/wrap2.json`)), w2 = new Uint8Array(fs.readFileSync(`${aux}shapes/${bundle}/wrap2.bin`));
const cut = r => w2.subarray(r.off * 4, (r.off + r.n) * 4);
const wraps = j2.clusters.map(c => ({ g: c.t.G, pad: c.t.pad, leaves: c.n, inner: c.g / c.t.G, cells: cut(c.t) }));
const S = 260, size = 1, cl = top.clusters, vol = cl.reduce((a, c) => a + 4.19 * c.radius ** 3, 0), perImage = vol / cl.reduce((a, c) => a + c.count, 0);
const items = cl.map((c, i) => {
  const h = hulls[i], r = Math.cbrt(c.count * perImage / 4.19) * S * size, position = [h.c[0] * S, h.c[1] * S, h.c[2] * S];
  const item = { id: String(c.id), position, size: r, baseRadius: r, count: c.count, cluster: c, reach: r, seed: i };
  const sh = wraps[i], m = sh.leaves, edge = Math.cbrt(4.19 * r ** 3 / m);
  let far = 0; for (let k = 0; k < sh.cells.length; k += 4) far = Math.max(far, Math.hypot(...[0, 1, 2].map(a => Math.abs((sh.cells[k + a] + .5) / sh.g * 2 - 1) + 1 / sh.g)));
  item.vox = sh; item.size = sh.g * edge / 2; item.reach = item.size * far * 0.8; item.bound = item.size * far; item.inner = sh.inner;
  return item;
});
const mapHome = items.map((it, i) => [hulls[i].c[0] * S, hulls[i].c[1] * S, hulls[i].c[2] * S]);
const t0 = Date.now(), stats = spaceItems(items, { mode: 'cartogram', gap: 1.3, expand: 1, mapHome }), ms = Date.now() - t0;
const edges = items.map(it => 2 * it.size / it.vox.g).sort((a, b) => a - b);
top.tilesLayout = { layout: 'spaced', spacer: 'cartogram', gap: 1.3, expand: 1, spread: S, size, sizing: 'population', shape: 'wrap', stats: { ...stats, ms }, world: bundle,
  positions: items.map(it => it.position.map(v => +v.toFixed(4))), cubeEdge: { min: +edges[0].toFixed(3), median: +edges[edges.length >> 1].toFixed(3), max: +edges[edges.length - 1].toFixed(3) },
  note: `computed ${new Date().toISOString().slice(0, 10)} in node by pipeline/textworld/layout.mjs with visualizer/world3d/spacing.js (not in a browser)` };
const b = Buffer.from(JSON.stringify(top)); fs.writeFileSync(topPath, b); fs.writeFileSync(topPath + '.gz', zlib.gzipSync(b, { level: 6 }));
console.log(JSON.stringify({ bundle, items: items.length, ms, stats, cubeEdge: top.tilesLayout.cubeEdge, topJson: b.length }));
