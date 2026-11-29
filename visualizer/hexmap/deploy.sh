#!/usr/bin/env bash
# Deploy the hexmap page as static files: http://gsv.local:8800/hunt-lab/hexmap/
# No build step. Each deploy copies the scripts into v/<stamp>/ and points index.html there, so a reload never mixes
# cached old modules with new ones (phones especially). Old stamps beyond the last 3 are removed.
set -euo pipefail
cd "$(dirname "$0")"
OUT=~/.agent/hunt-lab/hexmap
mkdir -p "$OUT"
STAMP=$(date +%Y%m%d%H%M%S)
mkdir -p "$OUT/v/$STAMP"
cp ./*.js "$OUT/v/$STAMP/"
cp index.html "$OUT/index.html"
cp style.css "$OUT/style.css"
sed -i -E "s#src=\"./entry.js\"#src=\"./v/$STAMP/entry.js\"#; s#href=\"\./style\.css\"#href=\"./style.css?v=$STAMP\"#" "$OUT/index.html"
ls -1d "$OUT"/v/*/ | sort | head -n -3 | xargs -r rm -r
chmod -R a+rX "$OUT"
echo "deployed $STAMP to $OUT  ->  http://gsv.local:8800/hunt-lab/hexmap/"
