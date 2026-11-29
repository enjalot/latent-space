#!/usr/bin/env bash
# Build the public static site (GitHub Pages): the 3D map (visualizer/world3d) at the root and the hexagon map
# (visualizer/hexmap) at /hexmap/, both reading their data from R2 releases.
#   deploy/build-pages.sh                       # -> /data2/hunt-lab/pages-dist
#   RELEASE=20261127a deploy/build-pages.sh     # which R2 release prefix the 3D map reads (hunt/<RELEASE>/)
#   HEX_RELEASE=hexmap-20261129a                # which R2 release the hexagon map reads (hunt/<HEX_RELEASE>/hexmap/)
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
JS
STAMP=$(date -u +%Y%m%d%H%M%S); V="$OUT/v/$STAMP"; mkdir -p "$V"
mv "$OUT"/*.js "$OUT/shared" "$V/"; cp -r "$OUT/assets" "$V/assets"
sed -i -E "s#\"\./shared/#\"./v/$STAMP/shared/#g; s#src=\"\./([a-z0-9]+\.js)\"#src=\"./v/$STAMP/\1\"#; s#href=\"\./([a-z]+)\.css\"#href=\"./\1.css?v=$STAMP\"#; s#href=\"/hunt-lab/\"#href=\"./\"#" "$OUT"/*.html
# the hexagon map at /hexmap/: visualizer/hexmap with a public config.js (bundles and stores on the R2 hexmap release,
# MONET thumbnails rewritten to the store already in the bucket)
HEX_RELEASE=${HEX_RELEASE:-hexmap-20261129a}
HEX_DATA=${HEX_DATA:-$ASSETS/hunt/$HEX_RELEASE/hexmap/}
HEX_CONF=$(mktemp /data2/hunt-lab/cache/hexmap-config.XXXXXX.js)
cat > "$HEX_CONF" <<JS
/** Public build ($(git rev-parse --short HEAD), hexmap release $HEX_RELEASE). Written by deploy/build-pages.sh. */
export default {
  dataRoot: '$HEX_DATA',
  defaultBundle: 'monet104-plus8',
  toggle: [
    { bundle: 'monet104-base', label: 'MONET 103.6M' },
    { bundle: 'monet104-plus8', label: 'plus 8 collections' },
  ],
  rewrite: [['/hunt-lab/data/monet-thumbs128/', '$MONET_THUMBS']],
};
JS
bash visualizer/hexmap/deploy.sh "$OUT/hexmap" "$HEX_CONF" >/dev/null; rm -f "$HEX_CONF"
# one small link each way between the two maps (added to the built pages only)
LINK='style="position:fixed;right:10px;bottom:8px;z-index:50;font:12px system-ui,sans-serif;color:#cfd6df;background:rgba(10,14,20,.7);padding:3px 8px;border-radius:4px;text-decoration:none"'
sed -i "s|</body>|<a href=\"./hexmap/\" $LINK>2D hexagon map: MONET 104M →</a></body>|" "$OUT/index.html"
sed -i "s|</body>|<a href=\"../\" $LINK>← 3D map: British Library</a></body>|" "$OUT/hexmap/index.html"
touch "$OUT/.nojekyll"
echo "built $OUT ($(du -sh "$OUT" | cut -f1), $(find "$OUT" -type f | wc -l) files), data from $DATA"
