#!/usr/bin/env bash
# Build the public static site (GitHub Pages): the 3D map (visualizer/world3d) at the root and the hexagon map
# (visualizer/hexmap) at /hexmap/, both reading their data from R2 releases.
#   deploy/build-pages.sh                       # -> /data2/hunt-lab/pages-dist
#   RELEASE=20261130a deploy/build-pages.sh     # which R2 release prefix the 3D map reads (hunt/<RELEASE>/)
#   HEX_RELEASE=hexmap-20261207a                # which R2 releases the hexagon map reads (hunt/<release>/hexmap/): HEX_RELEASE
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
# Layout of the site: / is the index of maps (visualizer/home), /world3d/ the 3D map (it was at / until 2026-12-15; the
# index forwards old links that carry the 3D map's hash), /hexmap/ the hexagon maps, /shufflesnap/ the photo grids.
W="$OUT/world3d"; mkdir -p "$W"
rsync -aL --exclude '*.mjs' --exclude '*.cjs' --exclude '*.py' --exclude '*.sh' --exclude '*.md' --exclude '*.html' \
  --exclude __pycache__ --exclude node_modules --exclude measurements.json --exclude tools visualizer/world3d/ "$W/"
for p in $PAGES; do cp "visualizer/world3d/$p" "$W/"; done
cat > "$W/config.js" <<JS
/** Public build ($(git rev-parse --short HEAD), release $RELEASE): data on R2, no search service. Written by deploy/build-pages.sh. */
export const DATA = '$DATA';
export const MONET_THUMBS = '$MONET_THUMBS';
export const MONET_REFS = 'refs128';
export const SEARCH = null;
export const DEFAULT_WORLD = '${DEFAULT_WORLD:-world-monet-104m-voronoi-flat}';
export const HAS_EXPERIMENT = name => name.startsWith('surgery-');
export const MAP2D_URL = '../hexmap/';
export const HOME_URL = '../';
export const MAP2D = { 'world-monet-104m-voronoi-flat': 'monet104', 'world-v3-voronoi': 'bl1m' };
JS
STAMP=$(date -u +%Y%m%d%H%M%S); V="$W/v/$STAMP"; mkdir -p "$V"
mv "$W"/*.js "$W/shared" "$V/"; cp -r "$W/assets" "$V/assets"
sed -i -E "s#\"\./shared/#\"./v/$STAMP/shared/#g; s#src=\"\./([a-z0-9]+\.js)\"#src=\"./v/$STAMP/\1\"#; s#href=\"\./([a-z]+)\.css\"#href=\"./\1.css?v=$STAMP\"#; s#href=\"/hunt-lab/\"#href=\"../\"#" "$W"/*.html
# the hexagon map at /hexmap/: visualizer/hexmap with a public config.js (bundles and stores on the R2 hexmap release,
# MONET thumbnails rewritten to the store already in the bucket)
HEX_RELEASE=${HEX_RELEASE:-hexmap-20261207a}            # MONET (base, plus 8) and the British Library, with their stores
HEX_DATA=${HEX_DATA:-$ASSETS/hunt/$HEX_RELEASE/hexmap/}
OA_RELEASE=${OA_RELEASE:-hexmap-20261207b}                # OpenAlex Live: bundle 2026-11 (month by month) and the info files it names in earlier months' folders
OA_DATA=${OA_DATA:-$ASSETS/hunt/$OA_RELEASE/hexmap/}
FW_RELEASE=${FW_RELEASE:-hexmap-20261216c}                # FineWeb 2.17B (bundle fineweb2b-plus-openalex), names of 2026-12-16
FW_DATA=${FW_DATA:-$ASSETS/hunt/$FW_RELEASE/hexmap/}
BIG_RELEASE=${BIG_RELEASE:-hexmap-20261207d}              # TreeOfLife, LAION-Audio-XL, Re-LAION, with their stores
BIG_DATA=${BIG_DATA:-$ASSETS/hunt/$BIG_RELEASE/hexmap/}
AUDIO_RELEASE=${AUDIO_RELEASE:-hexmap-20261213a}            # LAION-Audio-XL with the regenerated names and the previews rebuilt 2026-12-13 (bundle audioxl365m-names-v3)
AUDIO_DATA=${AUDIO_DATA:-$ASSETS/hunt/$AUDIO_RELEASE/hexmap/}
ATL_RELEASE=${ATL_RELEASE:-hexmap-20261216b}              # Atlantic-CC 1.06B (bundle atlantic1b), names of 2026-12-16
ATL_DATA=${ATL_DATA:-$ASSETS/hunt/$ATL_RELEASE/hexmap/}
NEWS_RELEASE=${NEWS_RELEASE:-hexmap-20261217a}            # Historical Newspaper Photographs 1.21M (bundle newspapers1m + 256px store)
NEWS_DATA=${NEWS_DATA:-$ASSETS/hunt/$NEWS_RELEASE/hexmap/}
SNAP_RELEASE=${SNAP_RELEASE:-shufflesnap-20261213a}         # ShuffleSnap pyramids (bl1m, treeoflife233m, monet104-plus8, relaion514m, bl1m-all, monet104m)
SNAP_ROOT=${SNAP_ROOT:-$ASSETS/hunt/$SNAP_RELEASE/}
SNAP_DATA=${SNAP_DATA:-${SNAP_ROOT}shufflesnap/tiled}
NEWS_SNAP_RELEASE=${NEWS_SNAP_RELEASE:-shufflesnap-20261217a}  # ShuffleSnap pyramids for newspapers1m (cell grid + 1.21M full pyramid)
NEWS_SNAP_ROOT=${NEWS_SNAP_ROOT:-$ASSETS/hunt/$NEWS_SNAP_RELEASE/}
NEWS_SNAP_DATA=${NEWS_SNAP_DATA:-${NEWS_SNAP_ROOT}shufflesnap/tiled}
HEX_CONF=$(mktemp /data2/hunt-lab/cache/hexmap-config.XXXXXX.js)
# hidden: true = not in the map chooser, live by its link (#map=<id>). To list a map, delete its "hidden: true".
cat > "$HEX_CONF" <<JS
/** Public build ($(git rev-parse --short HEAD), hexmap releases $HEX_RELEASE, $NEWS_RELEASE, $OA_RELEASE, $FW_RELEASE, $BIG_RELEASE, $AUDIO_RELEASE, $ATL_RELEASE, shufflesnap $SNAP_RELEASE, $NEWS_SNAP_RELEASE). Written by deploy/build-pages.sh. */
export default {
  dataRoot: '$HEX_DATA',
  shuffleRoot: '$SNAP_ROOT',
  maps: [
    { id: 'bl1m', label: 'British Library 1.08M', bundle: 'bl1m', world3d: 'world-v3-voronoi' },      // first in the chooser (owner, 2026-12-07); defaultMap still opens MONET
    { id: 'newspapers1m', label: 'Newspaper Photos 1.21M', note: 'Europeana & Digital Commonwealth 1890–1969', bundle: 'newspapers1m', noun: ['photo', 'photos'], dataRoot: '$NEWS_DATA', shuffleRoot: '$NEWS_SNAP_ROOT' },      // second in the chooser by size (owner, 2026-12-17)
    { id: 'monet104', label: 'MONET + 8 collections', bundle: 'monet104-plus8', world3d: 'world-monet-104m-voronoi-flat',
      toggle: [{ bundle: 'monet104-base', label: 'MONET 103.6M' }, { bundle: 'monet104-plus8', label: 'plus 8 collections' }] },
    { id: 'openalex', label: 'OpenAlex', note: 'updated monthly', bundle: '2026-11', noun: ['work', 'works'], dataRoot: '$OA_DATA' },      // OpenAlex Live, month by month (listed, owner 2026-12-07)
    { id: 'treeoflife', label: 'TreeOfLife 233M', bundle: 'treeoflife233m', noun: ['organism', 'organisms'], dataRoot: '$BIG_DATA' },      // listed (owner, 2026-12-10)
    { id: 'audioxl', label: 'LAION-Audio-XL 365M', bundle: 'audioxl365m-names-v3', noun: ['clip', 'clips'], dataRoot: '$AUDIO_DATA' },      // listed (owner, 2026-12-10)
    { id: 'relaion', label: 'ReLAION-Natural 514M', bundle: 'relaion514m', noun: ['photo', 'photos'], dataRoot: '$BIG_DATA' },      // listed (owner, 2026-12-15)
    { id: 'atlantic1b', label: 'Atlantic-CC 1.06B', note: 'Common Crawl 2013–2026 + eval overlap', bundle: 'atlantic1b', noun: ['document', 'documents'], dataRoot: '$ATL_DATA' },      // listed (owner, 2026-12-16)
    { id: 'fineweb', label: 'FineWeb 2.17B', bundle: 'fineweb2b-plus-openalex', noun: ['document', 'documents'], dataRoot: '$FW_DATA' },      // listed whole, no steps toggle (owner, 2026-12-16)
  ],
  defaultMap: 'monet104',
  world3dUrl: '../world3d/',
  homeUrl: '../',
  rewrite: [['/hunt-lab/data/monet-thumbs128/', '$MONET_THUMBS']],
};
JS
bash visualizer/hexmap/deploy.sh "$OUT/hexmap" "$HEX_CONF" >/dev/null; rm -f "$HEX_CONF"
# ShuffleSnap photo grids at /shufflesnap/: MONET 104M and British Library 1M (every photo), TreeOfLife and Re-LAION (one photo per cell).
# The cell grids of MONET + 8 and the British Library are not listed here (owner, 2026-12-15); they stay in the hexmap's Grid button.
SNAP_CONF=$(mktemp /data2/hunt-lab/cache/shufflesnap-config.XXXXXX.js)
cat > "$SNAP_CONF" <<JS
/** Public build ($(git rev-parse --short HEAD), shufflesnap release $SNAP_RELEASE, hexmap release $HEX_RELEASE). Written by deploy/build-pages.sh. */
export default {
  dataBase: '$SNAP_DATA',
  hexDataBase: '${HEX_DATA%/}',
  hexmapUrl: '../hexmap/',
  homeUrl: '../',
  articleUrl: 'https://shufflesnap.lab.enjalot.org/',
  defaultMap: 'monet104m',
  rewrite: [
    ['/hunt-lab/data/monet-thumbs128/', '$MONET_THUMBS'],
    ['/hunt-lab/data/hexmap/stores/shared/newspapers1m-256/', '${NEWS_DATA}stores/shared/newspapers1m-256/'],
    ['/hunt-lab/data/hexmap/', '$HEX_DATA'],
  ],
  maps: [
    { id: 'monet104m', label: 'MONET 104M', subtitle: '103.5M photos · full pyramid', kind: 'items', maxTilePx: 128, hexmapId: 'monet104', hexBundle: 'monet104-base', hexBundleParam: 'monet104-base', noun: ['photo', 'photos'] },
    { id: 'newspapers1m-all', label: 'Newspaper Photos 1.21M', subtitle: '1.21M photos · full pyramid', kind: 'items', maxTilePx: 256, dataBase: '$NEWS_SNAP_DATA', hexDataBase: '${NEWS_DATA%/}', hexmapId: 'newspapers1m', hexBundle: 'newspapers1m', hexBundleParam: 'newspapers1m', noun: ['photo', 'photos'] },
    { id: 'bl1m-all', label: 'British Library 1M', subtitle: '1.08M photos · full pyramid', kind: 'items', maxTilePx: 256, hexmapId: 'bl1m', hexBundle: 'bl1m', hexBundleParam: 'bl1m', noun: ['photo', 'photos'] },
    { id: 'treeoflife233m', label: 'TreeOfLife 233M', subtitle: '903K cells with photos', kind: 'cells', maxTilePx: 256, hexmapId: 'treeoflife', hexBundle: 'treeoflife233m', hexBundleParam: 'treeoflife233m', noun: ['organism', 'organisms'] },
    { id: 'relaion514m', label: 'Re-LAION 514M', subtitle: '1.98M cells with photos · 2,400 regions', kind: 'cells', maxTilePx: 256, hexmapId: 'relaion', hexBundle: 'relaion514m', hexBundleParam: 'relaion514m', noun: ['photo', 'photos'] },
  ],
};
JS
bash visualizer/shufflesnap/deploy.sh "$OUT/shufflesnap" "$SNAP_CONF" >/dev/null; rm -f "$SNAP_CONF"
# Point HexMap's "Explore all 103.5M MONET photos" link at ../shufflesnap/ in the public build
sed -i -E "s#https://hexmap\.lab\.enjalot\.org/shufflesnap/#../shufflesnap/#g" "$OUT/hexmap/index.html"
# the home page at /: an index of the maps, one card each (visualizer/home; the list is written here, next to the configs it mirrors)
cp visualizer/home/index.html visualizer/home/home.css visualizer/home/home.js "$OUT/"; cp -r visualizer/home/assets "$OUT/assets"
sed -i -E "s#\./home\.css#./home.css?v=$STAMP#; s#\./home\.js#./home.js?v=$STAMP#" "$OUT/index.html"; sed -i -E "s#'\./sections\.js'#'./sections.js?v=$STAMP'#" "$OUT/home.js"
T=baked/design/thumb-dark.webp
P=./assets/previews      # animated previews (visualizer/home/tools/previews.mjs): <name>.mp4 loop, <name>.webp first frame
cat > "$OUT/sections.js" <<JS
/** Public build ($(git rev-parse --short HEAD)). Written by deploy/build-pages.sh: keep in step with the map lists above.
 *  kind: hex | grid | world. featured: the hexagon map shown large. preview / poster: the card's loop and still. */
export default [
  { kind: 'hex', title: '2D Hex maps', note: 'Each map renders one hexagon per small group of similar items, in named regions. Filter, color by collection, and open any hexagon to see what is inside.', maps: [
    { name: 'British Library', note: 'Book illustrations', count: '1.08M', href: './hexmap/#map=bl1m', thumb: '${HEX_DATA}bl1m/$T', preview: '$P/hex-bl1m.mp4', poster: '$P/hex-bl1m.webp' },
    { name: 'Newspaper Photos', note: 'Historical press photographs, 1890 to 1969', count: '1.21M', href: './hexmap/#map=newspapers1m', thumb: '${NEWS_DATA}newspapers1m/$T', preview: '$P/hex-newspapers1m.mp4', poster: '$P/hex-newspapers1m.webp' },
    { name: 'MONET + 8 collections', note: 'Web images, plus science and archive collections', count: '106M', href: './hexmap/#map=monet104', thumb: '${HEX_DATA}monet104-plus8/$T', preview: '$P/hex-monet104.mp4', poster: '$P/hex-monet104.webp', featured: true },
    { name: 'OpenAlex', note: 'Scholarly works, updated monthly', count: '126M', href: './hexmap/#map=openalex', thumb: '${OA_DATA}2026-11/$T', preview: '$P/hex-openalex.mp4', poster: '$P/hex-openalex.webp' },
    { name: 'TreeOfLife', note: 'Photos of organisms', count: '233M', href: './hexmap/#map=treeoflife', thumb: '${BIG_DATA}treeoflife233m/$T', preview: '$P/hex-treeoflife.mp4', poster: '$P/hex-treeoflife.webp' },
    { name: 'LAION-Audio-XL', note: 'Sound clips you can listen to', count: '365M', href: './hexmap/#map=audioxl', thumb: '${AUDIO_DATA}audioxl365m-names-v3/$T', preview: '$P/hex-audioxl.mp4', poster: '$P/hex-audioxl.webp' },
    { name: 'ReLAION-Natural', note: 'Natural photographs from the web', count: '514M', href: './hexmap/#map=relaion', thumb: '${BIG_DATA}relaion514m/$T', preview: '$P/hex-relaion.mp4', poster: '$P/hex-relaion.webp' },
    { name: 'Atlantic-CC', note: 'Web pages from Common Crawl, 2013 to 2026', count: '1.06B', href: './hexmap/#map=atlantic1b', thumb: '${ATL_DATA}atlantic1b/$T', preview: '$P/hex-atlantic1b.mp4', poster: '$P/hex-atlantic1b.webp' },
    { name: 'FineWeb', note: 'Web documents and scholarly works', count: '2.17B', href: './hexmap/#map=fineweb', thumb: '${FW_DATA}fineweb2b-plus-openalex/$T', preview: '$P/hex-fineweb.mp4', poster: '$P/hex-fineweb.webp' },
  ] },
  // TreeOfLife and Re-LAION photo grids are reached from their hexagon maps (the Grid toggle), not listed here (owner, 2026-12-15)
  { kind: 'grid', title: 'Photo grids', note: 'Maps can be rearranged into a gap-free grid of pictures, with neighbors kept close using [shufflesnap](https://github.com/kylemcdonald/shufflesnap).', maps: [
    { name: 'MONET', note: 'Every photo', count: '104M', href: './shufflesnap/#map=monet104m', thumb: '$SNAP_DATA/monet104m/tiles/0/0/0.webp', preview: '$P/grid-monet104m.mp4', poster: '$P/grid-monet104m.webp' },
    { name: 'Newspaper Photos', note: 'Every photograph', count: '1.21M', href: './shufflesnap/#map=newspapers1m-all', thumb: '$NEWS_SNAP_DATA/newspapers1m-all/tiles/0/0/0.webp', preview: '$P/grid-newspapers1m-all.mp4', poster: '$P/grid-newspapers1m-all.webp' },
    { name: 'British Library', note: 'Every illustration', count: '1.08M', href: './shufflesnap/#map=bl1m-all', thumb: '$SNAP_DATA/bl1m-all/tiles/0/0/0.webp', preview: '$P/grid-bl1m-all.mp4', poster: '$P/grid-bl1m-all.webp' },
  ] },
  { kind: 'world', title: '3D worlds', note: 'Fly a ship through the same data laid out in three dimensions.', maps: [
    { name: 'MONET', note: 'Web images in 1,821 rooms', count: '104M', href: './world3d/#world=world-monet-104m-voronoi-flat', thumb: './assets/world3d-monet104.jpg', preview: '$P/world-monet.mp4', poster: '$P/world-monet.webp' },
    { name: 'British Library', note: 'Book illustrations', count: '1.08M', href: './world3d/#world=world-v3-voronoi', thumb: './assets/world3d-bl1m.jpg', preview: '$P/world-bl1m.mp4', poster: '$P/world-bl1m.webp' },
  ] },
];
JS
# Google Analytics (GA4, gated to the public enjalot.github.io host so local/LAN builds are never counted)
GA_ID=${GA_ID:-G-W8EM95KSJZ}
GA_SNIPPET="<script>if(location.hostname==='enjalot.github.io'){var s=document.createElement('script');s.async=true;s.src='https://www.googletagmanager.com/gtag/js?id=${GA_ID}';document.head.appendChild(s);window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());gtag('config','${GA_ID}');}</script>"
GA_SNIPPET="$GA_SNIPPET" python3 -c "import os, sys
for p in sys.argv[1:]:
  s = open(p).read()
  if 'googletagmanager.com/gtag/js' not in s:
    open(p, 'w').write(s.replace('</head>', os.environ['GA_SNIPPET'] + '\n</head>', 1))
" "$OUT/index.html" "$W/index.html" "$OUT/hexmap/index.html" "$OUT/shufflesnap/index.html"
touch "$OUT/.nojekyll"
echo "built $OUT ($(du -sh "$OUT" | cut -f1), $(find "$OUT" -type f | wc -l) files), data from $DATA"
