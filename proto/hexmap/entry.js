/** entry: picks the bundle (hash, else the first default that exists) and loads the page that can draw it: main.js for
 *  baked bundles (manifest.baked), legacy.js for unbaked ones (the earlier page, which computes geometry itself). */
const ROOT = '/hunt-lab/data/hexmap/';
const DEFAULTS = ['monet-leaf-surgery-r6', 'monet-place-surgery-r6', 'monet-place-base', 'monet-even-surgery-r6', 'monet-even-base', 'fixture', 'viewer-synth'];
const h = new URLSearchParams(location.hash.slice(1));
let name = h.get('bundle');
if (!name) for (const n of DEFAULTS) { const r = await fetch(`${ROOT}${n}/manifest.json`, { method: 'HEAD' }).catch(() => null); if (r?.ok) { name = n; break; } }
window.HEX_BUNDLE = name;
const man = await fetch(`${ROOT}${name}/manifest.json`).then(r => (r.ok ? r.json() : null)).catch(() => null);
await import(man?.baked ? './main.js' : './legacy.js');
