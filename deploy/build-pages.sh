#!/usr/bin/env bash
# Build the public static site (GitHub Pages): the cluster prototype with its data read from the R2 release.
#   deploy/build-pages.sh                       # -> /data2/hunt-lab/pages-dist
#   RELEASE=20261127a deploy/build-pages.sh     # which R2 release prefix the site reads (hunt/<RELEASE>/)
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
PAGES=${PAGES:-index.html}                     # space-separated; story.html shapes.html breach.html are optional extras

rm -rf "$OUT"; mkdir -p "$OUT"
rsync -aL --exclude '*.mjs' --exclude '*.cjs' --exclude '*.py' --exclude '*.sh' --exclude '*.md' --exclude '*.html' \
  --exclude __pycache__ --exclude node_modules --exclude measurements.json --exclude surgery-view visualizer/world3d/ "$OUT/"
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
touch "$OUT/.nojekyll"
echo "built $OUT ($(du -sh "$OUT" | cut -f1), $(find "$OUT" -type f | wc -l) files), data from $DATA"
