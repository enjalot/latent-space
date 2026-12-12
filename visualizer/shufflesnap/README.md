# ShuffleSnap photo viewer

[Open MONET](https://hexmap.lab.enjalot.org/shufflesnap/) to pan across 103,489,920 individual photos in a 10,170 × 10,176 grid. It uses a Canvas 2D renderer, a multiresolution WebP mosaic, native thumbnails at deep zoom and the source cell’s member records for inspection.

## Overview grids

The three representative grids live inside [the atlas](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/). Use **Grid ⇄** in the header or **ShuffleSnap** in Layout. The atlas moves the retained cells between positions and shapes in its own WebGL2 canvas. Its camera, zoom guide, names, counts and book work in both layouts. Filters and region preview mosaics resume in hex view. Embedded tours can request the same change in place.

| Grid | Retained | Original hexes |
| --- | ---: | ---: |
| [MONET + 8](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=monet104&layout=grid) | 1,077,395 | 1,077,400 |
| [TreeOfLife](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=treeoflife&layout=grid) | 903,430 | 957,919 |
| [Re‑LAION](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=relaion&layout=grid) | 1,982,977 | 2,095,721 |

The companion map list routes to these layouts. Original grid hashes still open in the standalone viewer. The [interactive article](https://shufflesnap.lab.enjalot.org/#cluster-morph) owns the separate color and cluster experiment.

## Data and deployment

The lab configuration in config.js expects same-origin byte ranges under /hunt-lab/data/hexmap/. The atlas deploy script ships its own grid drawing code with the atlas. Other configurations leave the layout switch hidden. Run `experiments/shufflesnap/overview.py` after changing the saved assignments or references to rebuild the lab's layout files. The standalone MONET viewer has a separate entry point.

See the [experiment log](../../experiments/shufflesnap/README.md) for verification, browser checks and the opt-in page format.
