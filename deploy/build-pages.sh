#!/usr/bin/env bash
# Build the public static site (GitHub Pages): the 3D map (visualizer/world3d) at the root and the hexagon map
# (visualizer/hexmap) at /hexmap/, both reading their data from R2 releases.
#   deploy/build-pages.sh                       # -> /data2/hunt-lab/pages-dist
#   RELEASE=20261130a deploy/build-pages.sh     # which R2 release prefix the 3D map reads (hunt/<RELEASE>/)
#   HEX_RELEASE=hexmap-20261206a                # which R2 releases the hexagon map reads (hunt/<release>/hexmap/): HEX_RELEASE
#                                               # (MONET, BL), OA_RELEASE (OpenAlex), FW_RELEASE (FineWeb), BIG_RELEASE (ToL, audio, Re-LAION)
# Same snapshot as visualizer/world3d/deploy.sh (no build step, scripts in a per-build folder so browsers never mix
# versions), plus a config.js that points at R2 and turns the LAN-only search service off.
set -euo pipefail
cd "$(dirname "$0")/.."
RELEASE=${RELEASE:-20261130a}
ASSETS=${ASSETS:-https://assets.latent.download}
DATA=${DATA:-$ASSETS/hunt/$RELEASE/}
# MONET thumbnails: the 128 px store latent-craft already keeps on R2 (owner's choice, 2026-11-27); the worlds' refs128/ point into it
MONET_THUMBS=${MONET_THUMBS:-$ASSETS/monet/thumbs/full-128-20260908a/shards/}
OUT=${OUT:-/data2/hunt-lab/pages-dist}
PAGES=${PAGES:-index.html}                     # space-separated; the explanation pages are in experiments/explainers, not in the site

rm -rf "$OUT"; mkdir -p "$OUT"
rsync -aL --exclude '*.mjs' --exclude '*.cjs' --exclude '*.py' --exclude '*.sh' --exclude '*.md' --exclude '*.html' \
  --exclude __pycache__ --exclude node_modules --exclude measurements.json --exclude tools visualizer/world3d/ "$OUT/"
for p in $PAGES; do cp "visualizer/world3d/$p" "$OUT/"; done
cat > "$OUT/config.js" <<JS
/** Public build ($(git rev-parse --short HEAD), release $RELEASE): data on R2, no search service. Written by deploy/build-pages.sh. */
export const DATA = '$DATA';
export const MONET_THUMBS = '$MONET_THUMBS';
export const MONET_REFS = 'refs128';
export const SEARCH = null;
export const DEFAULT_WORLD = '${DEFAULT_WORLD:-world-monet-104m-voronoi-flat}';
export const HAS_EXPERIMENT = name => name.startsWith('surgery-');
export const MAP2D_URL = './hexmap/';
export const MAP2D = { 'world-monet-104m-voronoi-flat': 'monet104', 'world-v3-voronoi': 'bl1m' };
JS
STAMP=$(date -u +%Y%m%d%H%M%S); V="$OUT/v/$STAMP"; mkdir -p "$V"
mv "$OUT"/*.js "$OUT/shared" "$V/"; cp -r "$OUT/assets" "$V/assets"
sed -i -E "s#\"\./shared/#\"./v/$STAMP/shared/#g; s#src=\"\./([a-z0-9]+\.js)\"#src=\"./v/$STAMP/\1\"#; s#href=\"\./([a-z]+)\.css\"#href=\"./\1.css?v=$STAMP\"#; s#href=\"/hunt-lab/\"#href=\"./\"#" "$OUT"/*.html
# the hexagon map at /hexmap/: visualizer/hexmap with a public config.js (bundles and stores on the R2 hexmap release,
# MONET thumbnails rewritten to the store already in the bucket)
HEX_RELEASE=${HEX_RELEASE:-hexmap-20261207a}            # MONET (base, plus 8) and the British Library, with their stores
HEX_DATA=${HEX_DATA:-$ASSETS/hunt/$HEX_RELEASE/hexmap/}
OA_RELEASE=${OA_RELEASE:-hexmap-20261207b}                # OpenAlex Live: bundle 2026-11 (month by month) and the info files it names in earlier months' folders
OA_DATA=${OA_DATA:-$ASSETS/hunt/$OA_RELEASE/hexmap/}
FW_RELEASE=${FW_RELEASE:-hexmap-20261207c}                # FineWeb: its three bundles
FW_DATA=${FW_DATA:-$ASSETS/hunt/$FW_RELEASE/hexmap/}
BIG_RELEASE=${BIG_RELEASE:-hexmap-20261206d}              # TreeOfLife, LAION-Audio-XL, Re-LAION, with their stores: still the release they are live on
                                                          # (2026-12-07 interim: hexmap-20261207d is copying; switch when the owner says)
BIG_DATA=${BIG_DATA:-$ASSETS/hunt/$BIG_RELEASE/hexmap/}
HEX_CONF=$(mktemp /data2/hunt-lab/cache/hexmap-config.XXXXXX.js)
# hidden: true = not in the map chooser, live by its link (#map=<id>). To list a map, delete its "hidden: true".
cat > "$HEX_CONF" <<JS
/** Public build ($(git rev-parse --short HEAD), hexmap releases $HEX_RELEASE, $OA_RELEASE, $FW_RELEASE, $BIG_RELEASE). Written by deploy/build-pages.sh. */
export default {
  dataRoot: '$HEX_DATA',
  maps: [
    { id: 'bl1m', label: 'British Library 1.08M', bundle: 'bl1m', world3d: 'world-v3-voronoi' },      // first in the chooser (owner, 2026-12-07); defaultMap still opens MONET
    { id: 'monet104', label: 'MONET + 8 collections', bundle: 'monet104-plus8', world3d: 'world-monet-104m-voronoi-flat',
      toggle: [{ bundle: 'monet104-base', label: 'MONET 103.6M' }, { bundle: 'monet104-plus8', label: 'plus 8 collections' }] },
    { id: 'openalex', label: 'OpenAlex', note: 'updated monthly', bundle: '2026-11', noun: ['work', 'works'], dataRoot: '$OA_DATA' },      // OpenAlex Live, month by month (listed, owner 2026-12-07)
    { id: 'treeoflife', label: 'TreeOfLife 233M', bundle: 'treeoflife233m', noun: ['organism', 'organisms'], dataRoot: '$BIG_DATA',
      hidden: true },      // TreeOfLife: hidden until release 7d has finished copying and the owner says to list them
    { id: 'audioxl', label: 'LAION-Audio-XL 365M', bundle: 'audioxl365m', noun: ['clip', 'clips'], dataRoot: '$BIG_DATA',
      hidden: true },      // LAION-Audio-XL: hidden until release 7d has finished copying and the owner says to list them
    { id: 'relaion', label: 'ReLAION-Natural 514M', bundle: 'relaion514m', noun: ['photo', 'photos'], dataRoot: '$BIG_DATA',
      hidden: true },      // Re-LAION: hidden until release 7d has finished copying and the owner says to list them
    { id: 'fineweb', label: 'FineWeb + OpenAlex 2.17B', bundle: 'fineweb2b-plus-openalex', noun: ['document', 'documents'], dataRoot: '$FW_DATA',
      toggle: [{ bundle: 'fineweb1b', label: 'FineWeb 1.01B' }, { bundle: 'fineweb1b-plus-openalex', label: '+ OpenAlex 125M' }, { bundle: 'fineweb2b-plus-openalex', label: '+ FineWeb 1.03B more' }],
      hidden: true },      // FineWeb 1.01B / 1.14B / 2.17B: hidden from the index, live by link (owner, 2026-12-06)
  ],
  defaultMap: 'monet104',
  world3dUrl: '../',
  rewrite: [['/hunt-lab/data/monet-thumbs128/', '$MONET_THUMBS']],
};
JS
bash visualizer/hexmap/deploy.sh "$OUT/hexmap" "$HEX_CONF" >/dev/null; rm -f "$HEX_CONF"
# Google Analytics (GA4, gated to the public enjalot.github.io host so local/LAN builds are never counted)
GA_ID=${GA_ID:-G-W8EM95KSJZ}
GA_SNIPPET="<script>if(location.hostname==='enjalot.github.io'){var s=document.createElement('script');s.async=true;s.src='https://www.googletagmanager.com/gtag/js?id=${GA_ID}';document.head.appendChild(s);window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());gtag('config','${GA_ID}');}</script>"
GA_SNIPPET="$GA_SNIPPET" python3 -c "import os, sys
for p in sys.argv[1:]:
  s = open(p).read()
  if 'googletagmanager.com/gtag/js' not in s:
    open(p, 'w').write(s.replace('</head>', os.environ['GA_SNIPPET'] + '\n</head>', 1))
" "$OUT/index.html" "$OUT/hexmap/index.html"
touch "$OUT/.nojekyll"
echo "built $OUT ($(du -sh "$OUT" | cut -f1), $(find "$OUT" -type f | wc -l) files), data from $DATA"
