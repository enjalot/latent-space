# Text worlds: the RENDER track (2026-11-27)

> Paths renamed on 2026-11-29: repository paths below were updated to the new layout (`visualizer/`, `experiments/`);
> paths inside the `latent-hunt-lab-text` worktree are as they were when this was written.

Goal: names and titles in the three.js flying world that are high quality and legible, with mock-ups of what it could
look like and a module the prototype can adopt.

- Pages: http://gsv.local:8800/hunt-lab/text-lab/render/ (`index.html`, `techniques.html`, `signs.html`, `cells.html`, `scale.html`)
- Code: `gsv:~/code/latent-hunt-lab-text/proto/text-lab/render/` (library in `lib/`, tools in `tools/`, `deploy.sh`)
- Data, atlases, screenshots: `gsv:/data2/hunt-lab/text/render/` (its `README.md` lists every file)
- Everything was looked at in headless Chromium with **software GL (SwiftShader on a CPU), device pixel ratio 1**.
  Not a GPU, not a phone, not a high-density screen. Frame times are relative only.

## 1. Survey: text in WebGL / WebGPU for three.js, as of November 2026

Versions and dates are from the npm registry / GitHub on 2026-11-27. "Small" = capitals 6 to 12 px; "steep" = a surface
turned 60° or more.

| approach | small sizes and steep angles | cost | bytes | Unicode | licence, state |
| --- | --- | --- | --- | --- | --- |
| **Multi-channel distance field, pre-baked** ([msdfgen](https://github.com/Chlumsky/msdfgen) 1.13.1, [msdf-atlas-gen](https://github.com/Chlumsky/msdf-atlas-gen) 1.4; `mtsdf` = three channels + true distance) | Sharp corners at any magnification. Small: fine if the shader keeps the edge one pixel wide (msdfgen README: the range on screen "must never be lower than 1") and takes several taps when minified. Mipmaps corrupt the median ([PlayCanvas thread](https://forum.playcanvas.com/t/engine-v2-migration-causing-issues-with-text-ui/42418?page=2)) | 1 quad per glyph; any number of strings in one draw if you instance them | one atlas per face: **0.95 MB PNG, 3.2 to 3.7 MB texture** for our 740 characters at 40 px/em (measured) | only what you bake; fallback faces can be packed into the same atlas | MIT, active |
| JS wrappers: [msdf-bmfont-xml](https://registry.npmjs.org/msdf-bmfont-xml) 2.8.0, [three-bmfont-text](https://registry.npmjs.org/three-bmfont-text) 3.0.1 (2020, dead), [three-msdf-text-utils](https://cdn.jsdelivr.net/npm/three-msdf-text-utils@1.5.0/README.md) 1.5.0 (three ≥ 0.178, has a WebGPU node material) | as above | one geometry per text; no instancing across strings | as above | as above | MIT / ISC |
| **[troika-three-text](https://github.com/protectwise/troika/tree/main/packages/troika-three-text)** 0.54.0 | Single-channel fields made at run time (64 px glyph cells by default): corners round; blur at oblique angles is an open issue ([#137](https://github.com/protectwise/troika/issues/137)) | one draw call per `Text` ([forum measurement](https://discourse.threejs.org/t/instanced-labels-with-troika-three-text/72117)); `BatchedText` is one draw but still marked experimental | no atlas download; fonts fetched at run time | the best story: automatic Noto fallback for any script (fetched from a CDN unless self-hosted) | MIT, active |
| **Slug** (Lengyel): glyph outlines evaluated per pixel | Exact coverage at any size and angle; no atlas resolution to run out of | 1 quad per glyph; fragment cost grows with outline complexity | curve data in textures, small | whatever the font has | **Patent US 10,373,352 dedicated to the public domain, effective 2026-03-17** ([Lengyel's post](https://terathon.com/blog/decade-slug.html)); reference shaders [MIT or Apache-2.0](https://github.com/EricLengyel/Slug). HarfBuzz ships an implementation (`hb-gpu`, since 14.0, still called experimental). three.js ports are alpha: [three-text](https://github.com/countertype/three-text) 0.6.5, [@pmndrs/glyph](https://github.com/pmndrs/glyph) 0.1.0 (WebGPURenderer only) |
| **Canvas 2D drawn into a texture** (today's `signposts.js`; [three-spritetext](https://github.com/vasturiano/three-spritetext)) | Native shaping and hinting. With mipmaps + anisotropic filtering it reads as well as the fields at small sizes (measured below); blurs when magnified past the drawing size | one texture region per string | **0.85 MB of texture per string** at 44 px type with mipmaps (measured, 7 strings in 5.9 MB) | everything the browser can draw, for free | n/a |
| Pre-baked text textures (KTX2) | as canvas | no draw cost; transfer per string | large per string; for an ATLAS: UASTC keeps the field within 0.15 texel near edges at a quarter of the memory, ETC1S does not (0.46 texel, 22% of edge texels flip; measured, `ktx2-field-error.json`, not rendered) | baked | basisu Apache-2.0 |
| Instanced glyph quads, many strings in one draw | orthogonal to the above: it is how you draw 100,000 strings | [pmndrs/uikit](https://github.com/pmndrs/uikit) 1.0.78 instances every glyph of every label; no published 100,000-string benchmark found | 12 bytes a glyph here | – | MIT |
| [three-mesh-ui](https://registry.npmjs.org/three-mesh-ui) 6.5.4 | MSDF, per-block meshes | – | – | baked | MIT, unmaintained since 2023-03; successor is uikit |
| Other: Will Dobbie's [vector textures](https://wdobbie.com/post/gpu-text-rendering-with-vector-textures/), Vello, Pathfinder, thorvg | vector quality | none is a three.js path today | – | – | – |

Not verified: Evan Wallace's article (blocked), any measured study of block-compressed MSDF atlases other than the one
here, whether three-text's Slug path runs under the classic `WebGLRenderer`, the hb-gpu licence text.

**Recommended stack.** Pre-baked `mtsdf` atlas per typeface (msdf-atlas-gen, 40 px per em, range 8, PNG, no mipmaps, no
block compression) + one instanced draw for all strings + a hand-written shader with msdfgen's edge rule and four taps a
pixel + levels of detail in the vertex shader. That is `experiments/text3d/textlib/`. Slug is the upgrade for the few
signs you fly right up to, once a three.js port is past alpha; troika's run-time fields are the practical way to cover
the 0.3% of titles in scripts the atlas lacks.

## 2. What was measured

### Characters the titles use (`tools/coverage.py`, `coverage.json`)

| | OpenAlex | Wikipedia |
| --- | ---: | ---: |
| titles | 2,000,000 | 625,156 (distinct, 4 shards) |
| characters | 149.7 M | 10.6 M |
| distinct characters | 6,242 | 392 |
| median / 90th / 99th percentile length | 82 / 136 / 198 | 16 / 32 / 52 |
| ASCII | 99.54% | 99.49% |
| accents / Cyrillic / Greek / maths | 0.066% / 0.12% / 0.022% / 0.004% | 0.44% / ~0 / ~0 / ~0 |
| Chinese, Japanese, Korean, Arabic, Hebrew, Thai, Indic | 0.08% | ~0 |

The baked set is every character seen at least 5 times that the face or Noto Sans / Noto Sans Math can draw: **746
characters = 99.934% of all title characters**. Whole titles drawn with no missing character: OpenAlex 99.69%, Wikipedia
99.998%. What falls back: anything else is drawn as a white square and counted (2,416 further characters were seen at
least 5 times, 2,178 of them Chinese / Japanese and Korean). Alone, without the Noto fallback: Inter 99.59% of OpenAlex
titles whole, IBM Plex Sans Condensed 99.56%, Overpass 98.73% (no Greek), Atkinson Hyperlegible Next 96.12% (Latin only).

### Typefaces (all SIL Open Font Licence 1.1; `pagedata/faces.json`)

| face | capitals per 100 px at 10 px capitals | text characters per 100 px at 8 px capitals | atlas | PNG | own glyphs / from Noto |
| --- | ---: | ---: | --- | ---: | --- |
| IBM Plex Sans Condensed | **13.5** | **20.8** | 892² | 0.95 MB | 584 / 156 |
| Overpass (highway-sign heritage) | 12.1 | 18.9 | 916² | 0.96 MB | 559 / 183 |
| Inter | 11.9 | 18.5 | 940² | 0.95 MB | 647 / 99 |
| Atkinson Hyperlegible Next | 11.6 | 18.3 | 912² | 1.07 MB | 312 / 428 |

Measured on the 152 container signs (capitals) and 3,200 OpenAlex titles (as written). The condensed face fits 13% more
on a band than Inter. Atkinson takes more than half its glyphs from the fallback, so Greek and Cyrillic change style.
Bake time 0.2 to 0.7 s per atlas. Smaller atlas arms: 24 px/em 0.54 MB PNG / 1.5 MB texture; 64 px/em 1.9 / 8.5 MB;
single channel 0.28 / 0.85 MB; ASCII only 0.12 / 0.42 MB.

### Legibility by optical reader (`tools/ocr_all.sh`, `ocr/summary-*.json`, table on `techniques.html`)

13 techniques × 5 views × dark and light ground × 3 sets of OpenAlex titles × 6 sizes = 2,340 rows, each photographed,
flattened back to face-on, enlarged to 32 px capitals and read by Tesseract 5 (tesseract.js, English, single line).
"Readable" = at least 90% of letters and digits right at that size and every larger one. 6 rows behind each cell.

Smallest readable capital height, pixels:

| technique | face-on | turned 30° | turned 60° | turned 75° | leaned back 60° |
| --- | ---: | ---: | ---: | ---: | ---: |
| canvas, redrawn at the exact size | 6 | 6 | 12 | over 24 | 8 |
| canvas, 44 px, no mipmaps | 8 | 8 | 16 | over 24 | 10 |
| canvas, 44 px, mipmaps, anisotropic 8 (today's signs) | 6 | 6 | 10 | 24 | 8 |
| canvas, 88 px, mipmaps, anisotropic 16 | 6 | 6 | 10 | 24 | 8 |
| single-channel field, 1 tap | 6 | 6 | 12 | 24 | 8 |
| multi-channel field, fixed softness | 8 | 8 | 16 | over 24 | 10 |
| multi-channel field, msdfgen rule, 1 tap | 6 | 6 | 12 | 24 | 8 |
| multi-channel field, slanted rule, 1 tap | 6 | 6 | 12 | over 24 | 10 |
| **multi-channel field, msdfgen rule, 4 taps** | 6 | 6 | 10 | 24 | 6 |
| multi-channel field, slanted rule, 4 taps | 6 | 6 | 10 | 24 | 8 |
| multi-channel field, mipmapped atlas | 6 | 6 | 12 | 24 | 12 |
| multi-channel field, 24 px/em atlas, 4 taps | 6 | 6 | 10 | 24 | 6 |
| multi-channel field, 64 px/em atlas, 16 taps | 6 | 6 | 10 | 24 | 6 |

Share of characters read right at 8 px capitals turned 60°: msdfgen rule 1 tap 65%, **4 taps 86%**, slanted 1 tap 54%,
slanted 4 taps 85%, single channel 65%, mipmapped atlas 66%, canvas with mipmaps 84%, 88 px canvas 88%, 24 px/em 88%.

What this says:

1. **Face-on and up to 30°, everything sensible reads down to 6 px capitals.** The two classic mistakes (no mipmaps on a
   canvas texture; a fixed soft band on a field) cost one size step.
2. **Turned 60° the floor is 10 to 12 px; at 75° it is 24 px** for every technique: there are 2.8 pixels per character
   across. No renderer fixes a sign seen edge-on. Signs must face the camera or be large.
3. **Four taps per pixel is the gain** on turned and small text (65% → 86%). The "slanted" edge rule I wrote does not
   help: alone it is worse (54%), with four taps it is the same. The library default is msdfgen's rule + 4 taps.
4. **On legibility alone, the mipmapped canvas texture is as good as the field.** The field wins on memory (12 bytes
   a glyph against about 850 KB a string) and on staying sharp when you fly up to it, not on small sizes.
5. A 24 px/em atlas reads as well as 40 px/em at these sizes (less minification) at 43% of the bytes; 40 was kept for
   large signs. A mipmapped multi-channel atlas is worse when leaned back (12 px against 6).

Legibility tricks, smallest readable capitals face-on · turned 60° (3 rows per cell, so coarse):

| | pictures ground, nothing | + halo | + plate | dark ground, weight +0.02 em | dark ground, gamma 1.6 |
| --- | --- | --- | --- | --- | --- |
| field, msdfgen rule, 4 taps | 10 · 12 | 6 · 10 | 8 · 10 | 6 · 8 | 6 · 10 |
| canvas 44 px, mipmaps | 12 · 24 | 6 · 10 | 6 · 10 | 6 · 8 | 6 · 10 |

On a busy ground a halo or a plate is worth two size steps face-on. A little extra weight for light text on dark is
worth one step when turned (10 → 8). Gamma alone changed nothing measurable.

**Limits of the proxy.** Tesseract is not a person: it was given flattened, enlarged, high-contrast rows, so it measures
whether the information survived rendering, not comfort or reading speed. It reads English words with a language model
(real titles help it guess). Six rows per cell (three for the tricks) means a difference of one size step is within
noise: the 24 px/em atlas scored 57% and 49% at 6 px turned 60° on two runs of the same setting. Device pixel ratio 1
only; a 2× screen halves every pixel number here. No comparison against a supersampled reference image was done.

### Frame cost

Per-panel draw time on the techniques page (7 strings, about 305 glyphs, a 710 × 330 px panel, software GL, two runs on
a quiet machine): canvas-textured quads 0.8 to 1.2 ms; field with 1 or 4 taps 2.5 to 2.8 ms (four taps cost no more than
one here); 16 taps 5.5 to 6.0 ms. Under load the same numbers scattered between 3 and 11 ms with no stable order, so treat
them as rough. A real GPU is needed to say what four taps cost there.

### Scale (`scale.html`, `logs/scale-bench.jsonl`)

100,000 OpenAlex titles (wrapped to 4 lines of 11 ems: 83% of their characters) + 2,000 signs, in a 450-unit cube.
Built in **2.4 s** (layout 1.9 s): **6,340,336 title glyphs** + 66,460 sign glyphs; buffers 88.9 MB for the titles
(76 MB of glyphs at 12 bytes + 12.8 MB of string records), 12.8 MB for the bare cards, 1.3 MB for the signs. 4 to 12 draw
calls. Frame time below is **software GL on a CPU** (headless Chromium, 1500×1100, each frame forced to finish by reading
a pixel back): only the ratios mean anything.

| titles held as | outside the map | among the signs | inside a dense region |
| --- | ---: | ---: | ---: |
| 100,000 in one batch, levels of detail in the vertex shader | 28.5 s · 5 draws · 6.41 M glyphs sent | 29.8 s | 31.4 s |
| 100,000 in 64 regions, regions out of reading range skipped | **0.74 s** · 4 draws · 66 K glyphs | 10.7 s · 12 draws · 2.07 M glyphs | 9.5 s |
| 10,000 in one batch, no levels of detail | 7.2 s · 5 draws · 703 K glyphs | 4.1 s | 3.9 s |
| 10,000 in one batch, levels of detail in the shader | 2.9 s | 3.2 s | 3.1 s |
| 10,000 in 64 regions | **0.32 s** · 66 K glyphs | 1.3 s · 268 K glyphs | 1.3 s |

- Cost here is per glyph SENT, about 4.5 microseconds each, drawn or not: the vertex shader (8 texture fetches per
  vertex) is what software GL pays for. Fading in the shader saves the pixels, not the vertices. **Skipping whole
  regions on the CPU is the lever**: 38× outside the map, 3× inside it with regions as coarse as a quarter of the world.
- The no-levels-of-detail arm at 100,000 titles did not finish three frames in 20 minutes and was dropped.
- For the game this says: build text per entered cluster (hundreds of cells, 30,000 to 100,000 glyphs), not for the
  world; keep the 2,000 signs (66,000 glyphs, 1.3 MB) always loaded. Whether a real GPU draws 6 M instanced glyphs at
  frame rate was not measured.
- The page's own "frame" readout before this fix used `gl.finish()`, which does not wait in this browser, and showed
  30 to 50 ms; those were not frame times. It now reads a pixel back.

## 3. Mock-ups: what read best

Screenshots in `gsv:/data2/hunt-lab/text/render/shots/` (also served under `/hunt-lab/data/text/render/shots/`).

**Outside (`signs.html`).** Real shells have small flat faces and jagged girths: on the eight British Library shells the
largest flat rectangle on a side is typically 3×2 to 5×2 squares, and the outline at the girth has up to 26 runs with the
longest 4 squares.

1. **Band, the whole name on every side** (square belt): from any viewpoint you see one or two sides, each with the whole
   name on up to two lines. `signs-treatments.png`, `signs-sides-8-shells.png`.
2. **Band with an icon medallion**: the medallion carries identity from far, the band the name from near.
3. **Lettered large across each side** (on the outermost squares of the side's outline): capitals 2.4× taller than the
   name-on-a-face plate on the same shell (14.6 px against 6.1 px in the screenshot), no plate needed.
4. **Sign above, facing you** stays the most legible per pixel because it is always face-on (see finding 2).

**Inside (`cells.html`).** At 8 px capitals (the size the reader still read turned 30°) a cube face 64 px wide holds 4 lines: a median of **33 characters** of an OpenAlex title in IBM Plex Sans Condensed (29 in Inter) when the median title here is 91 characters; 8% of titles fit whole. At 96 px: 74 characters, 43% whole; at 128 px: 93% whole. Wikipedia article titles (median 15 characters) fit whole on 96% of 64 px faces. (800 titles laid out per cell; table on the page.)

1. **Icon far, title near** on the cube face: far cells stay quiet, text appears where it can be read.
2. **Peek list**: ten titles at a fixed reading size beside the aimed cell.
3. **Title card under the aim point**: one whole title (or a passage) at reading size.
4. **Cells as cards facing you**: the most text readable at once (always face-on), at the cost of the room's solidity.

## 4. What did not work

- **Band hugging the shape**: runs are too short for words (26 runs, longest 4 squares on the test shell); words scatter
  around corners. The square belt is the usable band.
- **A ticker flowing around the belt**: a 31-character name shows "NUCLEAR | AND HIGH" from one viewpoint. The name per
  side fixes it.
- **Name on a flat face**: faces on real shells are too small (capitals about 6 px at a normal viewing distance).
- **Vertical banner**: readable, but sideways, and it floats free of the shape like the sign above without its legibility.
- **Book spines**: 40% of title characters, sideways.
- **Title fitted to the face in five lines**: 96% of characters drawn, but capitals of 4 px across the room: unreadable.
- **The slanted edge rule** (my own addition to the shader): no measured benefit; kept selectable, not default.
- **Mipmapping a multi-channel atlas**: worse than not.
- 2,000 signs that all keep a readable size overlap into a wall of plates (`shots/scale-10k-among-signs-wall.png`, names
  out to 110 units). Signs need a short naming range (names near, icons further, nothing far), which the batch does per
  string; the page now names signs within about 55 units.

## 5. Not done, not checked

- No real GPU, no phone, no 2× screen. No Safari / Firefox.
- No run-time fallback for scripts outside the atlas (white squares for 0.3% of OpenAlex titles).
- Names are the old label-made signs (`s5b`), not the naming track's (nothing under `naming/openalex/final/` when this
  was finished). Icons are 40 placeholder symbols from Noto Sans Symbols 2; the icons track had no README or atlas yet.
- Shells are British Library clusters used as shapes; no OpenAlex or Wikipedia world existed yet.
- Not wired into the prototype (`visualizer/world3d/`); fog, the breach transition and picking are untouched.
- Slug and troika were surveyed, not run.
- No structural-similarity comparison against a supersampled reference.

## 6. Open questions for the owner

1. Belt with the name on every side as the default outside treatment, with the facing sign kept for the aimed cluster?
2. Inside: icons on cells with titles on approach, plus the peek list: is losing the title-on-every-cube look acceptable?
3. Typeface: IBM Plex Sans Condensed (13% more characters) for bands and cells; is its look right for the world, or Inter?
4. Is a white square acceptable for Chinese / Japanese / Korean / Arabic titles for now, or is the run-time fallback wanted
   before a text world ships?
5. Names over about 30 characters need two lines or a cut on any band: should the naming track target a length?
