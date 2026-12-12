# ShuffleSnap photo viewer

[Open MONET](https://hexmap.lab.enjalot.org/shufflesnap/) to pan across 103,489,920 individual photos in a 10,170 × 10,176 grid. It uses a Canvas 2D renderer, a multiresolution WebP mosaic, native thumbnails at deep zoom and the source cell’s member records for inspection.

## Overview grids

The three representative grids live inside [the atlas](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/). Use **Grid ⇄** in the header or **ShuffleSnap** in Layout. A WebGL2 pass moves one point per included source cell. The atlas hosts a same-origin copy of the tile renderer under its existing header and sidebar. Click a square to open its members, then use the book's HexMap link to return to that hex. Filters stay in the hex view. Embedded article flights stay on the hex renderer.

| Grid | Retained | Original hexes |
| --- | ---: | ---: |
| [MONET + 8](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=monet104&layout=grid) | 1,077,395 | 1,077,400 |
| [TreeOfLife](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=treeoflife&layout=grid) | 903,430 | 957,919 |
| [Re‑LAION](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=relaion&layout=grid) | 1,982,977 | 2,095,721 |

The companion map list routes to these layouts. Original grid hashes still open in the standalone viewer. The [interactive article](https://shufflesnap.lab.enjalot.org/#cluster-morph) owns the separate color and cluster experiment.

## Data and deployment

The lab configuration in config.js expects same-origin byte-range hosting under /hunt-lab/data/hexmap/. Running the atlas deploy script with its lab configuration includes the grid client in the versioned release. Other configurations leave the layout switch hidden. Regenerate the overview sidecars whenever assignments change. The full photo demo and the atlas each have a copy of the viewer in a deployed release, so refresh both for client changes.

See the [experiment log](../../experiments/shufflesnap/README.md) for verification, browser checks and the opt-in page format.
