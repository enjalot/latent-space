#!/usr/bin/env bash
# Deploy the hexmap design study to the LAN server: http://gsv.local:8800/hunt-lab/hexmap-design/
# No build step. Writes only ~/.agent/hunt-lab/hexmap-design/. The fixture is not copied: the page reads it from
# /hunt-lab/data/hexmap-design/fixture/ (= /data2/hunt-lab/hexmap-design/fixture/, made by build_fixture.py) and the
# contact sheets from /hunt-lab/data/hexmap-design/shots/ (made by shots.mjs).
# Scripts, styles, themes and fonts go into v/<stamp>/ so a browser never mixes cached old modules with new ones;
# the last three stamps are kept.
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/hexmap-design
case "$OUT" in */hunt-lab/hexmap-design) ;; *) echo "refusing: $OUT"; exit 1;; esac
STAMP=$(date +%Y%m%d%H%M%S); V="$OUT/v/$STAMP"
mkdir -p "$V"
cp ./*.js ./*.css "$V/"; cp -r themes fonts "$V/"
cp index.html "$OUT/index.html"
sed -i -E "s#(src|href)=\"\./([a-z-]+)\.(js|css)\"#\1=\"./v/$STAMP/\2.\3\"#g" "$OUT/index.html"
ls -1d "$OUT"/v/*/ | sort | head -n -3 | xargs -r rm -rf
chmod -R a+rX "$OUT"
echo "deployed to $OUT  ->  http://gsv.local:8800/hunt-lab/hexmap-design/"
