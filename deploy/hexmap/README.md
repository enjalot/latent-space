# deploy/hexmap: the hexagon map on a static host + R2 (prepared, nothing sent)

The 2D page (`proto/hexmap/`) next to the 3D one: page on GitHub Pages, data on Cloudflare R2 under the same bucket
and the same `/hunt/` cache rule as the 3D release (`deploy/README.md` on `master`). Nothing here uploads, pushes or
changes Cloudflare. Plan, numbers and licence review: `studies/map2d/RELEASE.md`.

| file | what | touches |
| --- | --- | --- |
| `viewer-config.patch` | for the viewer agent to apply (`git apply -p1 deploy/hexmap/viewer-config.patch`): adds `proto/hexmap/config.js` (data root, store-URL rewrites, default bundles), makes `bundle.js`, `entry.js`, `main.js` read it; relative store URLs resolve against the bundle folder | `proto/hexmap/` (after the viewer agent applies it) |
| `build-pages.sh` | static copy of the page with the public `config.js` (`RELEASE=… OUT=…`); `TEST_DATA=/hunt-lab/data/hexmap/` builds the public code path against LAN data | a local folder |
| `plan.py` | objects, bytes, cost and >512 MB objects for any bundles (default the two 104M ones) | nothing |

Checked on 2026-11-29 (`studies/map2d/RELEASE.md`, "Hosting"): the patched page built with `TEST_DATA` opened
`monet104-leaf-surgery` and filled a book with MONET thumbnails fetched from the public R2 store
(`https://assets.latent.download/monet/thumbs/full-128-20260908a/shards/`, two range requests each, CORS `*`,
`Range` allowed). The patch was generated against `proto/hexmap` at 786a331; regenerate it if the viewer moved on.

Order to go live (each step needs the owner's go-ahead): see "Checklist" in `studies/map2d/RELEASE.md`.
