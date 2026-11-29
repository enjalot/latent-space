# Text worlds: the PROTO track (2026-11-27)

> Paths renamed on 2026-11-29: repository paths below were updated to the new layout (`visualizer/`, `experiments/`);
> paths inside the `latent-hunt-lab-text` worktree are as they were when this was written.

A flyable text world: a copy of the cluster prototype that loads the two text worlds, with every picture replaced by
colour and text, and the owner's text options on the settings panel so they can be compared by flying.

- Page: http://gsv.local:8800/hunt-lab/text-proto/ (served copy `gsv:~/.agent/hunt-lab/text-proto/`)
- Code: `gsv:~/code/latent-hunt-lab-text/proto/text-proto/` (`deploy.sh` writes only the served copy above; the live
  picture prototype `cluster-proto` and `visualizer/world3d/`, `visualizer/world3d/shared/` were not touched)
- Sidecar data and screenshots: `gsv:/data2/hunt-lab/text/proto/` (README there)
- Everything was looked at in headless Chromium with **software GL (SwiftShader), 1280 x 720, device pixel ratio 1**.
  Not a GPU, not a phone. Nobody has flown it by hand yet.

## Links (options are in the address, so a link is a comparison)

| | OpenAlex | Wikipedia |
| --- | --- | --- |
| start | `…/text-proto/#world=world-openalex-v1` | `…/text-proto/#world=world-wikipedia-v1` |
| outside a cluster | add `&outside=sign` (default), `band`, `medallion`, `face` (key **T** cycles) | same |
| cells | add `&cells=both` (default: icon far, title near), `icon`, `title` (key **Y** cycles) | same |
| colours | `&palette=domain` (default, 4 colours), `field` (shades of the 4), `mono` | always one colour |
| other | `&regions=0` region labels off, `&tags=0` cluster names off, `&peek=0` aim card off, `&stats=1` frame rate and bytes | same |

The gear (key K) shows these six first; the prototype's older knobs are behind "all knobs". Keys 1 / 2 switch world.

## What it does

**Stage 1 (flying).** Both worlds load, you fly, aim, breach into a cluster and see its cells. Shells are the worlds
track's cuboid shrink-wrap shells in its stored spaced layout (nothing is laid out in the page). A leaf is drawn at its
`cell`. Colour instead of pictures: OpenAlex by the majority field of a cluster, folded into OpenAlex's four domains
(physical / life / health / social sciences: four colours, legend bottom left); inside a cluster a cell takes a shade of
its own field's domain colour; Wikipedia is one amber. Glow still means count (halo outside, lit frames inside).
Everything that needed thumbnails is gone from the copy, not left failing: atlases, face atlases, near mosaics, the
photo ring, the photo sheet and viewer, image search, the hunt, the map-of-points layers, picture tiers (KTX2).
The console is clean in every scripted flight (0 errors, 0 warnings, 0 failed requests).

**Stage 2 (text).**

- *All in-world text goes through one file*, `textlayer.js` (`addSign`, `addIcon`, `addBand`, `addFaceName`,
  `addCellTitle`, `show`, `update`), implemented on the render track's library (`experiments/text3d/textlib`, IBM Plex
  Sans Condensed semibold atlas): one draw for all glyphs, one for plates.
- *Outside a cluster*, three distance levels (`labels.js`), measured in cluster radii:
  far = **region labels only** (the 139 / 143 containers, capitals, drawn over everything);
  mid (inside 15 radii) = the cluster's **short name on a small camera-facing sign** (medallion option: its icon);
  near (inside 5.5 radii; 11 for the face option) = the option: (a) the sign, (b) a **band** on a dark belt around the
  shell, (c) an **icon medallion** with the name standing on it, (d) the **name on the largest flat face** of each side.
  Camera-facing labels never overlap: five times a second the nearest claim their screen space first, the aimed
  cluster's sign wins and warms, and a sign whose cluster is behind another shell is left out (signs are drawn over
  everything so they are never half cut).
- *Inside*, a cell is a dark cube in a frame of its colour with (a) an icon, (b) its title fitted to the face in up to
  four lines, or (c) the icon from far and the title from near (swap at 11 cube sides). Aiming at a cell shows a
  **card** of fixed size beside the ship: the cell's name, 3 preview lines at once, 8 titles after 140 ms. Clicking
  opens the **list**: OpenAlex title + year · field · topic + DOI link; Wikipedia article title + how the passage
  starts (original case, from the pack track's passage store) + link to the article; a row opens to the whole passage.
- The tag under the ship shows the short name, the count and the region, then the long line.
- Kept from earlier rounds: signs face the camera, few colours, glow = count, tight cuboid shells, the breach and its
  rules, the trail at the top (its first part is the way out; Esc and "grow back out" too), no layout shift (card,
  list and rows are fixed sizes).

## What came from the other tracks, and what was missing

| track | used | missing on 2026-11-27 06:40 |
| --- | --- | --- |
| worlds | `world-openalex-v1`, `world-wikipedia-v1` (shells, spaced layout, leaves, majority labels, placeholder names) | – |
| render | `lib/` (atlas loader, field shader, layout with wrap and fit-to-box, instanced batch, band builder, face rectangles), Plex Condensed atlas, its placeholder symbol atlas | no fog in the text material (text ignores the scene fog; distance fades are per string) |
| pack | `texttiles.js` and the tiles of both worlds: cell names, preview lines, full lists, DOIs, Wikipedia passages | – (so the planned fallback, reading the hierarchy's title blobs by range, was not written) |
| icons | its picks for the 4,516 **OpenAlex topics** and its `atlas/all`, repacked by `build_icons.py` into two small atlases keyed by topic id (clusters and regions: 700 icons; all topics: 1,394) | picks for the worlds' own levels (its finals are on the older s5b cut: 152 / 2,003, other ids) and **any pick for Wikipedia**: Wikipedia shows the render track's placeholder symbols, which mean nothing |
| naming | – | **`/data2/hunt-lab/text/naming/<dataset>/final/` did not exist.** Every name shown is a placeholder: OpenAlex clusters and regions = majority subfield, the long line = its three commonest labels, cells = majority topic; Wikipedia = commonest article titles. `world.js` `loadNames` is the one place to attach the real ones (`name` for signs, `long` for the tag) |

## Bytes (measured in the page with Resource Timing; `jobs/*.log`)

Before flight:

| | OpenAlex | Wikipedia |
| --- | ---: | ---: |
| world (top.json, shells, hulls, names; gzip copies) | 4,835,570 | 2,615,218 |
| typeface atlas (png + json) | 1,203,790 | 1,203,790 |
| placeholder symbols | 166,308 | 166,308 |
| **total, default options** | **6,205,668** | **3,985,316** |
| + cluster icon atlas, only with `outside=medallion` | 1,994,674 | – |

Per entered cluster (one cluster each: OpenAlex 700 "Polymers and Plastics", 8,548 works in 116 cells; Wikipedia 900,
2,454 passages in 33 cells):

| | OpenAlex | Wikipedia |
| --- | ---: | ---: |
| interior (cells json + rows bin) | 100,611 | 28,011 |
| text tiles manifest, once per world | 15,559 | 32,287 |
| preview pack of the cluster's **region** (names, icon ids, 3 preview lines for every cell of its 14 / 15 clusters) | 143,555 | 19,383 |
| aiming at a cell: its titles block (one ranged request) | 2,611 | about 8,500 |
| opening the list: label table once (56,930 / 300) + the cell's DOI block | 57,441 | 300 (links are made from titles) |
| Wikipedia, opening one passage: index page + block of 16 passages | – | not measured |
| **entering and aiming at one cell, as measured** | **259,725** | **84,202** |
| + topic icon atlas, once, the first time cells show icons (`cells=icon` or `both`, OpenAlex); the label table then comes at entry, not at the first list | 3,992,475 | – |

So with the default options the first OpenAlex cluster costs 4.31 MB as measured (`jobs/oa-in-icon.log`), 93% of it the icon atlas; `cells=title` costs 0.26 MB.
In-world text held on the GPU (glyph and string buffers, besides the 3.2 MB atlas texture): outside, sign 0.7 / 0.8 MB,
medallion 0.9 / 1.1 MB, face 3.2 / 3.2 MB, band 5.0 / 4.4 MB (OpenAlex / Wikipedia); one cluster's cells 0.04 to 0.3 MB.

## Frame rate

Software GL only: about 20 to 22 frames a second outside and inside on both worlds at 1280 x 720 (the page's own counter),
with any option (jobs logs). That says the text adds no visible cost there; it says nothing about a phone or a real GPU.
One view could not be judged: from 9 to 12 radii a frame of the OpenAlex world takes over two minutes in software GL
(screenshots timed out). My guess is the count halos, which cover the screen many times over in that view; **not
checked** (not tried with halos or labels off, not measured on a GPU).

## What I would decide differently now

1. **The camera-facing sign is the legible option; band and face are near-only decoration on these shells.** The
   shrink-wrap shells are ragged, so a band that hugs them breaks into runs too short for a word (I now fall back to a
   straight belt around the bounding rectangle when the hugging one cannot hold the widest word at full size), and the
   largest flat rectangle of a side is often two or three cubes, so a name "large on the biggest face" is small.
   If names on the shell matter, close the shells' dents first (a smoother wrap), or accept the belt standing off the shell.
2. **Draw signs over everything and leave out the hidden ones, instead of depth-testing them.** With depth testing,
   nearer shells cut signs in half all over a dense world; that was the largest loss of legibility seen. Signs are now
   drawn on top, and a sign whose cluster is behind another shell (a ball test on the line of sight) is not drawn.
3. **Region labels work from far and get in the way from mid distance.** They were capped at 21 px and switched off
   inside 3 region radii; a tint or outline per region would say "these belong together" better than a label does.
4. **The names now limit legibility more than the rendering does.** Placeholder names repeat: five regions called
   Surgery, twenty cubes in one cluster called "Textile materials and evaluations". A title on a cube face is only worth
   its pixels if it differs from its neighbours'. The naming track's fine names are per fine node, and a fine node is
   several cells, so cells will still repeat: a cell needs a distinguishing line (its top title, or keywords) under
   the shared name, or the cells of one fine node should read as one block.
5. **Icons are the expensive text asset, not text.** 1.2 MB of typeface serves every string in both worlds; 700 cluster
   icons cost 2.0 MB and all topic icons 4.0 MB as multi-channel fields at 40 px. Icons are drawn at 20 to 50 px:
   the icons track's 32 px bitmap atlas (0.18 to 0.34 MB) or a single-channel field would do, and cells should fetch
   only their region's icons.
6. **The preview pack is per region, not per cluster**: 144 KB on OpenAlex for the one cluster you enter (its 13
   siblings ride along). Good when you visit neighbours; the pack's `range` mode would fetch one cluster's lines.
7. Shells are 72% (OpenAlex) and 55% (Wikipedia) of the bytes before flight; text is 22% and 34%.
8. Software GL cannot judge frame rate; this needs ten minutes on the owner's machine and phone.

## Not done, not checked

- Not flown by hand, not on a GPU, not on a phone, not in Safari. Touch layout of the card was written, not looked at.
- Naming finals and Wikipedia icons: not there, see above.
- Region labels use the containers' placeholder names and sit at the mass centre of their clusters; no outline or
  tint groups the clusters of a region.
- `band` builds a belt for every one of the 1,662 / 1,852 shells at load (about 90,000 glyphs, 30,000 strings, 5 MB of
  buffers on OpenAlex); it should be built for the nearest few dozen only.
- The 4 leaf350 worlds were not wired in. Search is off (it was an image search).
- Scripts outside the atlas (0.3% of OpenAlex titles) draw as squares on cube faces; the card and list are DOM text.

## Screenshots (`gsv:/data2/hunt-lab/text/proto/shots/`, software GL, 1280 x 720)

`oa` = OpenAlex cluster 700, `wiki` = Wikipedia cluster 900. "mid" = from 6 radii, "near" = from 3.

| what | files |
| --- | --- |
| start view (region labels only) | `oa-start.png`, `wiki-start.png` |
| outside (a) sign | `oa-out-sign-mid.png`, `oa-out-sign-near.png`, `wiki-out-sign-mid.png`, `wiki-out-sign-near.png` |
| outside (b) band | `oa-out-band-mid.png`, `oa-out-band-near.png`, `wiki-out-band-*.png` |
| outside (c) medallion | `oa-out-medallion-mid.png`, `oa-out-medallion-near.png`, `wiki-out-medallion-*.png` (placeholder symbols) |
| outside (d) face | `oa-out-face-mid.png`, `oa-out-face-near.png`, `wiki-out-face-*.png` |
| inside (a) icon only | `oa-in-icon.png`, `wiki-in-icon.png` (placeholder symbols) |
| inside (b) title on the face | `oa-in-title.png`, `wiki-in-title.png` |
| inside (c) icon far, title near | `oa-in-both.png`, `wiki-in-both.png` (both clusters are small enough that every cube is "near": titles) |
| aiming at a cell (card) | `oa-in-*-aim.png`, `wiki-in-*-aim.png` |
| a cell opened (list) | `oa-open.png`, `wiki-open.png` |

## For the other tracks

- **naming**: publish `final/` and say so; `world.js` `loadNames` attaches `name` (signs, bands, faces), `long` (tag under
  the ship) per level by id. A distinguishing line per cell would help more than a shared fine name (finding 4).
- **icons**: picks keyed by the worlds' ids (139 / 1,662 and 143 / 1,852) and anything for Wikipedia; a small atlas per
  region for cells. The 32 px bitmap atlas would be enough for what is drawn here.
- **pack**: some Wikipedia snippets start in the middle of a word ("zere People…" under the article Uzere).
- **render**: a fog term (or a per-batch fade to the scene's fog colour) and a per-string near fade would remove two
  workarounds here; a billboard's size follows its distance, not its depth, so labels grow by up to 1.3x toward the
  screen edge (the declutter had to copy that).

# Round 2 (2026-11-27, later): real names, the adopted changes, final icons

Everything above is round 1. This section replaces its "missing" rows and its frame-rate claim. Screenshots:
`gsv:/data2/hunt-lab/text/proto/shots/r2/` (same file names as round 1, plus `*-out-sign-terms0-near`, `*-in-term`,
`wiki-passage`, `slow-*`). 18 scripted flights (both worlds, every option): 0 console errors, warnings or failed requests.

1. **Names.** `build_names.py` repacks the naming track's finals into `proto/names/<world>.json.gz` (name, long line,
   key terms per region and cluster; 104 / 112 KB) and into the input of the pack track's builder, which was run
   unchanged (`jobs/tiles.sh`) into `/data2/hunt-lab/text/proto/tiles/<world>/` (the pack track's own tiles were left
   alone). Region labels, cluster signs, bands, faces, the tag's long line and cell names are now the real names.
2. **Signs** are the default, drawn over everything; a sign is dropped when its cluster is behind a nearer shell or its
   plate would overlap one of higher priority (aimed, then nearer, then fuller).
3. **Key terms under the sign** (`terms=0|1`). Default **on, but only on signs inside 7 radii**: there it is readable and
   tells neighbours apart; at mid distance two-line plates crowd each other, so farther signs stay one line.
4. **Regions**: each region's clusters share one of three quiet shades of their colour (`tint=0|1`, default on). No new
   hues. Neighbouring regions can get the same shade (not a map colouring); on one-colour Wikipedia it is the only
   region cue besides labels.
5. **A cell's own line** (`celltext=auto|title|term`). Default `auto`: OpenAlex = fine name + the word of its preview
   titles fewest sibling cells use ("Knitwear Design: Similarities"), because first titles are long and get cut;
   Wikipedia = its commonest article title, which is short and concrete (its distinct words were weak: "National").
   The fine name is the card's heading in both. Wikipedia passage starts now begin at a word. This default was set
   after the flights: the flights show `title` and `term` separately, `auto` itself was not re-flown.
6. **Belts** are built only for clusters inside 7 radii (at most 40) and freed on leaving: buffers 0.7 MB, was 5.0 / 4.4.
   **The slow far view is the shells in software GL, not something added here**: the same view took 107 s per capture
   by default, 120 s with halos off, 102 s with all labels off, 120 s with count light off (`jobs/slow-*.log`). It is
   1.6 M triangles of the shared picture shader rasterised on a CPU, as in the picture prototype; nothing was changed.
   **Correction to round 1:** the page's counter cannot read under 20 (the shared stage clamps a frame to 0.05 s), so
   "20 to 22 frames a second" meant nothing. Real frames in software GL take seconds. Frame rate is unmeasured.
7. **Icons**: the icons track's final picks for both worlds, from its bitmap atlases through small tables
   (`build_iconpicks.py`, so neither the 10 MB picks file nor a manifest is fetched). Medallions: `all/bitmap32.png`
   (32 px, 537 / 403 KB, only with `outside=medallion`). Cells: the region's `bitmap64.png` (64 px, median 44 / 26 KB)
   on entering a cluster there. Picks marked `fallback` (53 + 598 on OpenAlex, 28 + 164 on Wikipedia) show a two-letter
   monogram on cells and the name alone outside. `cells=both` stays the default: the icon from far, text from near.

Bytes, round 2 (Resource Timing):

| | OpenAlex | Wikipedia |
| --- | ---: | ---: |
| before flight, default | 6,309,426 | 4,097,197 |
| before flight with medallions | 6,852,643 | 4,516,229 |
| enter one cluster and aim, `cells=title` | 268,306 | 75,565 |
| the same with cell icons (default) | 338,643 (region atlas 69,516) | 121,501 (45,551) |
| open the list | +57,441 | +300 |
| open one Wikipedia passage (614 characters) | – | +8,021 |

Not done: no flight by hand, GPU or phone; `auto` not re-flown; the top-level icon atlas (`top/`) is unused (regions
have labels, not icons); region shades are not guaranteed to differ between neighbours.
