#!/usr/bin/env bash
# Copy the page to a folder served as static files.
#   deploy.sh <out dir> [config file]      e.g.  deploy.sh ~/.agent/hunt-lab/hexmap
# No build step. Scripts go into v/<stamp>/ and index.html points there, so a reload never mixes cached old modules
# with new ones (phones especially); the last 3 stamps are kept. The config file (default ./config.js) is copied in as
# config.js next to the scripts; themes/ (the design system) goes with the scripts, fonts/ beside style.css.
# One local copy: ~/.agent/hunt-lab/hexmap (https://hexmap.lab.enjalot.org/). hexmap-next is a symlink to it, kept so old links work.
set -euo pipefail
cd "$(dirname "$0")"
OUT=${1:?usage: deploy.sh <out dir> [config file]}; CONF=${2:-config.js}
mkdir -p "$OUT"
STAMP=$(date +%Y%m%d%H%M%S)
mkdir -p "$OUT/v/$STAMP"
for f in *.js; do case $f in config*.js) ;; *) cp "$f" "$OUT/v/$STAMP/";; esac; done
cp "$CONF" "$OUT/v/$STAMP/config.js"
cp -r themes "$OUT/v/$STAMP/themes"
cp tuning.json "$OUT/v/$STAMP/tuning.json"
mkdir -p "$OUT/fonts"; cp fonts/* "$OUT/fonts/"
cp index.html "$OUT/index.html"; cp style.css "$OUT/style.css"
sed -i -E "s#src=\"\./boot\.js\"#src=\"./v/$STAMP/boot.js\"#; s#href=\"\./style\.css\"#href=\"./style.css?v=$STAMP\"#" "$OUT/index.html"
ls -1d "$OUT"/v/*/ | sort | head -n -3 | xargs -r rm -r
chmod -R a+rX "$OUT"
echo "deployed $STAMP to $OUT"
