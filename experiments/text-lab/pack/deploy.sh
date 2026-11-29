#!/usr/bin/env bash
# Copies the pack page (static, no build step) to the served folder. Safe to re-run.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; repo="$(cd "$here/../../.." && pwd)"; out="$HOME/.agent/hunt-lab/text-lab/pack"
mkdir -p "$out"; cp "$here"/{index.html,page.js,report.js,page.css,texttiles.js,bench.html,bench.js,README.md} "$out"/ 2>/dev/null || true
cp "$repo/experiments/explainers/gallery.css" "$out/gallery.css"
/data2/hunt-lab/cluster/venv/bin/python - "$repo/studies/text/pack/results" "$out/data.js" <<'PY'
import json, sys, glob, os
d = {os.path.basename(f)[:-5]: json.load(open(f)) for f in sorted(glob.glob(sys.argv[1] + '/*.json')) if not f.endswith('.partial.json')}
d['worlds'] = sorted(os.path.basename(os.path.dirname(f)) for f in glob.glob('/data2/hunt-lab/text/pack/tiles/*/manifest.json'))
open(sys.argv[2], 'w').write('window.PACK = ' + json.dumps(d, separators=(',', ':'), ensure_ascii=False) + ';\n')
PY
chmod -R a+rX "$out"; echo "deployed to $out"
