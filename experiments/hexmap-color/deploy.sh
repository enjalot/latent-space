#!/usr/bin/env bash
# Deploy the colour study to the LAN server: http://gsv.local:8800/hunt-lab/hexmap-color/
# No build step. Writes only ~/.agent/hunt-lab/hexmap-color/. The fixtures are not copied: the page reads them from
# /hunt-lab/data/hexmap-color/fixture/ (= /data2/hunt-lab/hexmap-color/fixture/, made by build_groups.py).
# Scripts and styles go into v/<stamp>/ so a browser never mixes cached old modules with new ones; the last three stamps
# are kept. Fonts come from the first study's folder (read only).
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/hexmap-color
case "$OUT" in */hunt-lab/hexmap-color) ;; *) echo "refusing: $OUT"; exit 1;; esac
STAMP=$(date +%Y%m%d%H%M%S); V="$OUT/v/$STAMP"
mkdir -p "$V"
cp ./*.js ./*.css "$V/"; cp -r base "$V/"; cp -r ../hexmap-design/fonts "$V/"
[ -d shots ] && cp -r shots "$OUT/" || true
cp index.html "$OUT/index.html"
sed -i -E "s#(src|href)=\"\./([a-z0-9-]+)\.(js|css)\"#\1=\"./v/$STAMP/\2.\3\"#g" "$OUT/index.html"
ls -1d "$OUT"/v/*/ | sort | head -n -3 | xargs -r rm -rf
chmod -R a+rX "$OUT"
echo "deployed to $OUT  ->  http://gsv.local:8800/hunt-lab/hexmap-color/"
