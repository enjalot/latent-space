# Text worlds: the PROTO track (2026-11-27)

A flyable text world: a copy of the cluster prototype that loads the two text worlds, with every picture replaced by
colour and text, and the owner's text options on the settings panel so they can be compared by flying.

- Page: http://gsv.local:8800/hunt-lab/text-proto/ (served copy `gsv:~/.agent/hunt-lab/text-proto/`)
- Code: `gsv:~/code/latent-hunt-lab-text/proto/text-proto/` (`deploy.sh` writes only the served copy above; the live
  picture prototype `cluster-proto` and `proto/cluster/`, `proto/shared/` were not touched)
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
  `addCellTitle`, `show`, `update`), implemented on the render track's library (`proto/text-lab/render/lib`, IBM Plex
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
| world (top.json, shells, hulls, names; gzip copies) | 4,835,570 | BYTES_WIKI_WORLD |
| typeface atlas (png + json) | 1,203,790 | 1,203,790 |
| placeholder symbols | 166,308 | 166,308 |
| **total, default options** | **6,205,668** | **3,985,316** |
| + cluster icon atlas, only with `outside=medallion` | 1,994,674 | – |

Per entered cluster (one cluster each: OpenAlex 700 "Polymers and Plastics", 8,548 works in 116 cells; Wikipedia 900,
2,454 passages in 33 cells):

BYTES_TABLE

## Frame rate

Software GL only: about 20 to 22 frames a second outside and inside on both worlds at 1280 x 720 (the page's own counter),
with any option. That says the text adds no visible cost there; it says nothing about a phone or a real GPU.
One view could not be judged: from 9 to 12 radii a frame of the OpenAlex world takes over two minutes in software GL
(screenshots timed out). The picture prototype's count halos cover the screen many times over in that view; not measured
on a GPU, and not caused by the text (it was the same with labels off? **not checked**).

## What I would decide differently now

FINDINGS

## Not done, not checked

- Not flown by hand, not on a GPU, not on a phone, not in Safari. Touch layout of the card was written, not looked at.
- Naming finals and Wikipedia icons: not there, see above.
- Region labels use the containers' placeholder names and sit at the mass centre of their clusters; no outline or
  tint groups the clusters of a region.
- `band` builds a belt for every one of the 1,662 / 1,852 shells at load (about 90,000 glyphs, 30,000 strings, 5 MB of
  buffers on OpenAlex); it should be built for the nearest few dozen only.
- The 4 leaf350 worlds were not wired in. Search is off (it was an image search).
- Scripts outside the atlas (0.3% of OpenAlex titles) draw as squares on cube faces; the card and list are DOM text.
