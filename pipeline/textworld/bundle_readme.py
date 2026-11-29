"""README.md of a text world bundle from its sizes.json / displacement.json: bundle_readme.py <dataset> <bundle> <leaf size>"""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ds, n, l = sys.argv[1:4]; W = S.worlds; s = json.loads((W / n / 'sizes.json').read_text()); d = json.loads((W / n / 'displacement.json').read_text()); f = lambda x: f'{int(x):,}'
b = s['bytesBeforeFlight']; e = s['bytesPerEnteredContainer']; unit = 'works' if ds == 'openalex' else 'passages'; H = W / ds / 'hierarchy'
tb = int(np.load(H / 'text' / ('titles' if ds == 'openalex' else 'passages') + '.offsets.u64.npy', mmap_mode='r')[-1]) if False else int(np.load(H / 'text' / (('titles' if ds == 'openalex' else 'passages') + '.offsets.u64.npy'), mmap_mode='r')[-1])
per_row = tb / s['n']; med_rows = e['bin']['median'] / 10
extra = {'openalex': f"""Colour: every sub-container, container and leaf carries its majority `field` and `subfield` id (`top.json` `labelNames`).
Placeholder names (`proto-aux/names/{n}/names.json`, `clusters[i].label`): the majority subfield; `labels` = [subfield, topic, field].
The OpenAlex map is a thin folded sheet, so works pile into few cells and equal-count leaves fan out around them.""",
         'wikipedia': f"""No label colours exist for Wikipedia; `clusters[i].color` is the position-based colour of the picture worlds.
Placeholder names (`proto-aux/names/{n}/names.json`, `clusters[i].label`, `labels`): the three article titles with the most sampled
passages in the sub-container. Per passage, the article and chunk index are in the hierarchy (`rows.article`, `rows.chunk`)."""}[ds]
(W / n / 'README.md').write_text(f"""# {n}: {ds} as a flat text world ({f(s['n'])} {unit}, about {l} per leaf)

Format: `../WORLD-FORMAT.md`. Made by `pipeline/textworld/build_world.sh {ds} {n} {l}` (repo `{S.repo_label}`)
from the naming hierarchy `../{ds}/hierarchy/` (README there). No pictures: see "What differs" in the format file.

| | |
| --- | --- |
| containers (hierarchy `top`, in `top.json` `containers`) | {s['containers']} |
| sub-containers = the world's top-level shapes (`top.json` `clusters`) | {f(s['subContainers'])} |
| leaves | {f(s['leaves'])}; {unit} per leaf min / median / max {f(s['leafSize']['min'])} / {f(s['leafSize']['median'])} / {f(s['leafSize']['max'])} |
| leaves per sub-container, min / median / max | {f(s['leavesPerSubContainer']['min'])} / {f(s['leavesPerSubContainer']['median'])} / {f(s['leavesPerSubContainer']['max'])} |
| interior grid side, min / median / max | {f(s['grid']['min'])} / {f(s['grid']['median'])} / {f(s['grid']['max'])} |
| bytes before flight (gzip copies; no pictures) | {f(b['total'])}: top.json {f(b['files']['top.json.gz'])}, shells (wrap2) {f(b['files']['wrap2.bin.gz'] + b['files']['wrap2.json.gz'])}, voxel shapes {f(b['files']['shapes.bin.gz'] + b['files']['shapes.json.gz'])}, hulls {f(b['files']['hulls.json.gz'])}, names {f(b['files']['names.json.gz'])} |
| bytes per entered sub-container (json + bin, as stored) | median {f(e['total']['median'])}, p90 {f(e['total']['p90'])}, max {f(e['total']['max'])} (the bin is 10 bytes per row; the json gzips to a median of {f(e['jsonGz']['median'])}) |
| all interiors | {f(s['interiorBytesAll'])} bytes |
| shell cubes | tight (outside) {f(s['shellCubes']['tight'])}, median {f(s['shellCubes']['tightPerShellMedian'])} per shell; room (inside) {f(s['shellCubes']['room'])} |
| spaced layout | cartogram, {f(s['layout']['ms'])} ms in node; scale {s['layout']['scale']:.2f}, 5-nearest-neighbour agreement with the map {s['layout']['nn5']:.2f}, rank correlation of distances {s['layout']['rho']:.3f}, surface overlaps {s['layout']['surfOv']}; shell cube edge median {s['cubeEdge']['median']} m |

Text is NOT in the bundle: these byte counts are geometry and ids only. The {'titles' if ds == 'openalex' else 'passage text'} of the median sub-container
({f(med_rows)} {unit}) {'are' if ds == 'openalex' else 'is'} about {f(med_rows * per_row)} bytes uncompressed ({per_row:.0f} bytes per {unit[:-1]}); how to ship that is the pack track's question.

Where leaves sit ({d['sub_containers_sampled']} sub-containers sampled, `displacement.json`): {100 * d['leaves_in_their_own_cell']:.0f}% of leaves are in the grid cell of
their own rows' mean position; the rest moved to the nearest free cell, {d['displacement_cells']['mean']} cells on average (p90 {d['displacement_cells']['p90']:.0f}, max {d['displacement_cells']['max']}).
Draw a leaf's text at its `cell`, not at its rows' `xyz`.

{extra}

Not checked: the bundle has not been loaded in the prototype (which expects pictures) and nothing was rendered; `top.json`,
interiors and shell files were read back and checked for consistent counts and row sets.
""")
print(n, 'README written')
