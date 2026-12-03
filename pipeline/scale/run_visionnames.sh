#!/usr/bin/env bash
# Names from pictures for one built picture map (pipeline/hexmap/visionnames.py; plan: latent-labs
# guides/plan-hexmap-vision-naming-20261203.md). The OpenRouter key is read from ~/code/.env into the environment only.
#   run_visionnames.sh <map> <subject> <taxonomy|urls> <cap usd> [stage ...]
# stages (default: regions upper final): regions, upper, redo-dups (the duplicate passes again), final.
# Each stage resumes: regions done are kept, a failed call is retried on the next run.
#   e.g. run_visionnames.sh treeoflife233m 'living organisms across the Tree of Life' taxonomy 7.0
#        run_visionnames.sh relaion514m 'natural photographs across ReLAION-Natural 514M' urls 7.5 regions final
set -euo pipefail
M=$1; SUBJ=$2; HINT=$3; CAP=$4; shift 4
STAGES=("$@"); [ ${#STAGES[@]} -eq 0 ] && STAGES=(regions upper final)
K=$(grep -E '^(export )?OPENROUTER_(API_)?KEY=' ~/code/.env | head -1 | sed -E 's/^(export )?[A-Z_]+=//; s/^["'"'"']//; s/["'"'"']$//')
export OPENROUTER_KEY="$K" PYTHONUNBUFFERED=1 OMP_NUM_THREADS=2; unset K
cd "$(dirname "$0")/.."
P=/data2/hunt-lab/hexmap/build/env/bin/python
A=(--bundle /data2/hunt-lab/hexmap/$M --out /data2/hunt-lab/hexmap/naming-full/$M --subject "$SUBJ" --hint "$HINT" --cap-usd "$CAP")
for s in "${STAGES[@]}"; do
  case $s in
    regions) $P -m hexmap.visionnames regions "${A[@]}" --parallel 8 ;;
    upper) $P -m hexmap.visionnames upper "${A[@]}" --parallel 6 ;;
    redo-dups) $P -m hexmap.visionnames upper "${A[@]}" --parallel 6 --redo-dups ;;
    final) $P -m hexmap.visionnames final "${A[@]}" --parallel 8 ;;
    *) echo "unknown stage $s" >&2; exit 2 ;;
  esac
done
