#!/usr/bin/env bash
# Regenerate the synthetic baked test bundle: tools/make_test_bundle.sh <data root>   -> <data root>/test-synth/
# Needs python with numpy and pillow (PYTHON=..., default python3); the bundle stays outside the repository.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd); PY=${PYTHON:-python3}
OUT=${1:?usage: make_test_bundle.sh <data root>}/test-synth
rm -rf "$OUT"
"$PY" "$HERE/make_synth.py" "$OUT"
"$PY" "$HERE/densify_ids.py" "$OUT"     # the baker needs cluster and family ids 0..n-1
"$PY" "$REPO/pipeline/hexmap/bake.py" "$OUT" --workers 4
"$PY" "$HERE/fake_info.py" "$OUT"
echo "test bundle at $OUT"
