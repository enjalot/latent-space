#!/usr/bin/env bash
# Build the public static site (GitHub Pages): the 3D map (visualizer/world3d) at the root and the hexagon map
# (visualizer/hexmap) at /hexmap/, both reading their data from R2 releases.
#   deploy/build-pages.sh                       # -> /data2/hunt-lab/pages-dist
#   RELEASE=20261127a deploy/build-pages.sh     # which R2 release prefix the 3D map reads (hunt/<RELEASE>/)
#   HEX_RELEASE=hexmap-20261129d                # which R2 release the hexagon map reads (hunt/<HEX_RELEASE>/hexmap/)
# Same snapshot as visualizer/world3d/deploy.sh (no build step, scripts in a per-build folder so browsers never mix
# versions), plus a config.js that points at R2 and turns the LAN-only search service off.
set -euo pipefail
cd "$(dirname "$0")/.."
RELEASE=${RELEASE:-20261127a}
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
JS
STAMP=$(date -u +%Y%m%d%H%M%S); V="$OUT/v/$STAMP"; mkdir -p "$V"
mv "$OUT"/*.js "$OUT/shared" "$V/"; cp -r "$OUT/assets" "$V/assets"
sed -i -E "s#\"\./shared/#\"./v/$STAMP/shared/#g; s#src=\"\./([a-z0-9]+\.js)\"#src=\"./v/$STAMP/\1\"#; s#href=\"\./([a-z]+)\.css\"#href=\"./\1.css?v=$STAMP\"#; s#href=\"/hunt-lab/\"#href=\"./\"#" "$OUT"/*.html
# the hexagon map at /hexmap/: visualizer/hexmap with a public config.js (bundles and stores on the R2 hexmap release,
# MONET thumbnails rewritten to the store already in the bucket)
HEX_RELEASE=${HEX_RELEASE:-hexmap-20261129d}
HEX_DATA=${HEX_DATA:-$ASSETS/hunt/$HEX_RELEASE/hexmap/}
HEX_CONF=$(mktemp /data2/hunt-lab/cache/hexmap-config.XXXXXX.js)
cat > "$HEX_CONF" <<JS
/** Public build ($(git rev-parse --short HEAD), hexmap release $HEX_RELEASE). Written by deploy/build-pages.sh. */
export default {
  dataRoot: '$HEX_DATA',
  maps: [
    { id: 'monet104', label: 'MONET 103.6M', bundle: 'monet104-plus8', world3d: 'world-monet-104m-voronoi-flat', world3dLabel: 'MONET 104M in 3D',
      toggle: [{ bundle: 'monet104-base', label: 'MONET 103.6M' }, { bundle: 'monet104-plus8', label: 'plus 8 collections' }] },
    { id: 'bl1m', label: 'British Library 1.08M', bundle: 'bl1m', world3d: 'world-v3-voronoi', world3dLabel: 'British Library in 3D' },
  ],
  defaultMap: 'monet104',
  world3dUrl: '../',
  rewrite: [['/hunt-lab/data/monet-thumbs128/', '$MONET_THUMBS']],
};
JS
bash visualizer/hexmap/deploy.sh "$OUT/hexmap" "$HEX_CONF" >/dev/null; rm -f "$HEX_CONF"
# the 3D page links to the 2D map of the world it shows (built pages only; the hexmap page has its own link, config.world3dUrl)
LINK='style="position:fixed;right:10px;bottom:8px;z-index:50;font:12px system-ui,sans-serif;color:#cfd6df;background:rgba(10,14,20,.7);padding:3px 8px;border-radius:4px;text-decoration:none"'
TO2D="<a id=\"to2d\" href=\"./hexmap/\" $LINK>2D hexagon map →</a><script>(()=>{const m={'world-v3-voronoi':['bl1m','British Library'],'world-monet-104m-voronoi-flat':['monet104','MONET 104M']},a=document.getElementById('to2d'),d='${DEFAULT_WORLD:-world-monet-104m-voronoi-flat}',u=()=>{const w=new URLSearchParams(location.hash.slice(1)).get('world')||d,x=m[w];a.hidden=!x;if(x){a.href='./hexmap/#map='+x[0];a.textContent='2D hexagon map: '+x[1]+' →';}};u();addEventListener('hashchange',u);})()</script>"
TO2D="$TO2D" python3 -c "import os, sys; p = sys.argv[1]; s = open(p).read(); open(p, 'w').write(s.replace('</body>', os.environ['TO2D'] + '</body>', 1))" "$OUT/index.html"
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
