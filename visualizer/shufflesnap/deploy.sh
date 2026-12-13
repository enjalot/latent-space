#!/usr/bin/env bash
# Copy the ShuffleSnap viewer to a folder served as static files.
#   deploy.sh <out dir> [config file]      e.g.  deploy.sh /data2/hunt-lab/pages-dist/shufflesnap config.r2.js
# No build step. Scripts and tour data go into v/<stamp>/ so reloads never mix cached old modules with new ones.
set -euo pipefail
cd "$(dirname "$0")"
OUT=${1:?usage: deploy.sh <out dir> [config file]}; CONF=${2:-config.js}
mkdir -p "$OUT"
STAMP=$(date +%Y%m%d%H%M%S)
mkdir -p "$OUT/v/$STAMP"
for f in *.js; do case $f in config*.js) ;; *) cp "$f" "$OUT/v/$STAMP/";; esac; done
cp "$CONF" "$OUT/v/$STAMP/config.js"
for f in *-tour.json; do [ -f "$f" ] && cp "$f" "$OUT/v/$STAMP/"; done
if [ -d "../hexmap/fonts" ]; then
  mkdir -p "$OUT/fonts"
  cp ../hexmap/fonts/* "$OUT/fonts/"
fi
cp index.html "$OUT/index.html"
cp style.css "$OUT/style.css"
[ -f morph.html ] && cp morph.html "$OUT/morph.html"
sed -i -E "s#src=\"\./viewer\.js\"#src=\"./v/$STAMP/viewer.js\"#; s#href=\"\./style\.css\"#href=\"./style.css?v=$STAMP\"#" "$OUT/index.html"
sed -i -E "s#/hunt-lab/hexmap/fonts/#./fonts/#g" "$OUT/style.css"
ls -1d "$OUT"/v/*/ | sort | head -n -3 | xargs -r rm -r
chmod -R a+rX "$OUT"
echo "deployed shufflesnap $STAMP to $OUT"
