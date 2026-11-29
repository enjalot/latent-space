# experiments/explainers — pages that explain how the 3D world is made

Kept for explaining, not part of the viewer and not maintained with it. They import the viewer's modules
(`world.js`, `top.js`, `spacing.js`, `ship.js`, `shared/`) from `../../visualizer/world3d/` through their import maps,
so serve the repository root and open e.g. `http://localhost:8000/experiments/explainers/story.html?local=1` (they
read the same data as the viewer; see `visualizer/world3d/config.js`).

| page | what it shows |
| --- | --- |
| `story.html`, `storymonet.html`, `story100m.html`, `story100mleaf18.html` (`storymonet.js`, `story.css`) | how a world gets its rooms, stage by stage: BL 1M, MONET 19M, MONET 104M, a frozen leaf-18 snapshot |
| `storylegacy.html` (`story.js`) | the first story page, on `world-v2-cleiden65k` (checked 2026-11-29: it loads and plays; the five 404s it logs are optional `.gz` copies it asks for first, then reads the plain file) |
| `shapes.html` (`shapes.js`), `breach.html` (`breach.js`) | eight clusters: how each gets its shape; outside and breached (`gallery.css`) |
| `membrane.js` | hulls, grown shapes and shrink-wrap surfaces used by these pages |
| `surgery-view/` | diffs a map before and after a local-surgery update; it reads `../surgery-<tier>/`, so it is served from beside those folders in the data (`/hunt-lab/data/cluster/surgery-view/`) |
| `build_members.py`, `build_story_monet.py` | the sidecars only these pages read (`proto-aux/members/`, `proto-aux/story/`); they take the 3D pipeline settings (`configs/world3d.toml`, `pipeline/settings.py`) |

`./deploy.sh` copies them to `~/.agent/hunt-lab/explainers/` (`http://gsv.local:8800/hunt-lab/explainers/`) with the
viewer modules inside, and leaves a redirect stub at each old address under `cluster-proto/`. They are not part of the
public Pages site.
