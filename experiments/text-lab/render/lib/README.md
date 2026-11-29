# text-lab render library

Plain ES modules for drawing a lot of legible text in a three.js scene from a pre-baked distance-field font atlas.
No build step. Depends only on `three` (tested with the vendored 0.185.1, WebGL2 `WebGLRenderer`).
The four gallery pages one folder up are the worked examples.

```js
import { loadFontAtlas, createTextBatch, layoutInBox, plateOf } from './lib/index.js';

const font = await loadFontAtlas('./atlas/plexcond-semibold.json');      // + plexcond-semibold.png beside it
const batch = createTextBatch(font, { glyphs: 20000, strings: 500 });   // grows if you add more
const lay = layoutInBox(font, 'Nuclear and High Energy Physics', { width: 8, height: 2, maxLines: 2 });
batch.add({ glyphs: lay, size: lay.size, origin: [0, 3, 0], right: [1, 0, 0], up: [0, 1, 0],   // arrays, not Vector3
            color: '#f4ead8', plate: plateOf(lay.bounds), plateColor: '#0d1118' });
batch.commit();
scene.add(batch.object);
// every frame, before rendering:
batch.view(camera, viewportHeightInCssPixels * pixelRatio);
```

## Files

| file | what it is |
| --- | --- |
| `atlas.js` | `loadFontAtlas(jsonUrl, { imageUrl, mipmaps })` → `font`. Uploads the PNG untouched (no colour conversion, no premultiplied alpha, no mipmaps, linear filter) and builds the glyph table texture. `font.glyphs` is a `Map(code point → { i, advance, l, b, r, t, u0, v0, u1, v1, ink })`, `font.kern` a `Map(cp1 * 0x110000 + cp2 → ems)`. |
| `shader.js` | `FIELD_GLSL` (the fragment code: `tlCoverage(uv, bias, halo)`) and `fieldUniforms(font)`. Uniforms: `uAA` 0 fixed / **1 msdfgen's rule (default)** / 2 slanted, `uTaps` 1 / **4 (default)** / 16, `uGamma`, `uChannel` (1 = use only the true-distance channel), `uSharp`. |
| `layout.js` | No three.js. All lengths in ems. `shape`, `measure`, `wrap` (line limit + ellipsis), `fitToBox` (largest size that fits a box in up to N lines, else cut), `place` (glyph positions for lines), `layoutText` (= wrap + place), `layoutInBox` (= fit + place), `plateOf`, `applyCase`. |
| `batch.js` | `createTextBatch(font, { glyphs, strings, depthTest })` → `{ object, add, set, clear, commit, view, minPx, stats, material, plateMaterial }`. One draw call for all glyphs, one for all plates. |
| `band.js` | Band of text around a shape: `boxLoop`, `girthLoop(shape, y0, y1, { mode: 'belt' | 'hug' })`, `bandPlate(loop, { y0, y1, lift })`, `layoutBand(font, text, loop, { size, y })` → strings ready for `batch.add`. |
| `shell.js` | Cuboid shells (cells in a G³ grid): `solidFromCells`, `closeShape`, `shellGeometry`, `faceRects` (largest flat rectangle per side), `silhouetteRects` (largest rectangle of the side's outline, on the outermost squares). |

## A string in the batch

`batch.add({...})` returns the string's index; `batch.set(index, {...})` changes any field later (then `commit()`).

| field | meaning |
| --- | --- |
| `glyphs` | `{ n, x, y, id }` from `layout.js` (ems about the string's origin; `id` = index in the font's glyph table) |
| `origin`, `right`, `up`, `size` | where the text plane is (arrays of 3) and how many world units one em is |
| `mode` | `'fixed'` (hidden from behind), `'billboard'` (`right` / `up` are in view space: `[1,0,0]`, `[0,1,0]` faces the camera; `[0,1,0]`, `[-1,0,0]` is a sideways banner), `'both'` |
| `color`, `opacity`, `weight` | ink; `weight` moves the outline out (+) or in (−) in ems (0.02 is a visible step) |
| `plate`, `plateColor`, `plateOpacity` | a rounded backing plate, `[x0, y0, x1, y1]` in ems (`plateOf(lay.bounds)`) |
| `halo`, `haloColor` | an outline grown from the true-distance channel, width in ems (up to about 0.09 with the baked range) |
| `fade: [start, end]` | distance from the camera over which the string fades out; `start > end` makes it fade IN with distance (an icon standing in for far text) |
| `px: [min, max]` | clamp of the em's size on screen in pixels (0 = free). `[15, 15]` is text at a fixed size; `[0, 24]` stops a sign from growing in your face |

`batch.minPx = n` hides every string whose em is under n pixels on screen. Levels of detail are evaluated in the vertex
shader per string, so nothing is rewritten when the camera moves; a hidden glyph is moved outside the clip volume.

Cost: 12 bytes per glyph (`Int16 ×4` + `Float32`), 128 bytes per string (8 float texels), plus the atlas once
(about 0.95 MB to download and 3.2 to 3.7 MB of texture memory for a 740-character face at 40 px per em).

## Baking an atlas

`tools/bake_atlas.py <key> <face.ttf>` (wrapper: `tools/bake_all.sh`) runs `msdf-atlas-gen -type mtsdf -size 40 -pxrange 8`
over the characters in `charset.json` (made by `tools/coverage.py` from the titles themselves), takes characters the face
lacks from Noto Sans and then Noto Sans Math into the same atlas, and reads pair kerning through HarfBuzz. Output:
`<key>.png` + `<key>.json` in `/data2/hunt-lab/text/render/atlas/`. The generator binary was built from source under
`/data2/hunt-lab/text/render/build/` (see the data README).

## Known limits

- **Scripts outside the atlas** (Chinese, Japanese, Korean, Arabic, Hebrew, Thai, Indic: 0.07% of OpenAlex title
  characters, 0.3% of titles) are drawn as a white square (`font.missing`) and counted in `missing`. No run-time glyph
  page yet.
- No shaping: no ligatures, no right-to-left, no combining marks (text is composed with NFC first; leftovers are dropped).
- No fog term in the material; text ignores the scene's fog.
- Strings are transparent and not depth-sorted among themselves. Overlapping plates at different depths blend in draw order
  unless you set `plateMaterial.depthWrite = true` (the pages do, where cards overlap).
- `x`, `y` are stored in 1/128 em in an `Int16`: a string cannot be wider than ±256 ems about its origin.
- A string's 8 texels are re-uploaded with the whole string texture on `commit()` (12.8 MB at 100,000 strings):
  fine for building, not for per-frame animation of many strings. Animate with uniforms or `fade` / `px` instead.
