#!/bin/bash
# Round 2 on a comparison subtree: fill nodes that failed, redo the arms built on them, run the repair and mixed arms, judge everything, score.
#   run_round2.sh <dataset>
cd "$(dirname "$0")"; eval "$(python3 ../settings.py text env)"   # TEXT_PYTHON, TEXT_NAMING, TEXT_WORLDS: environment, else configs/text.toml
V=$TEXT_PYTHON; D=$1; R=$TEXT_NAMING/$D/runs/sub12
$V arms.py --dataset $D --run sub12 --arm B2 && $V arms.py --dataset $D --run sub12 --arm B1
rm -rf $R/B3 $R/B2t/fine.json
for a in B3 B2t B4 B3mix B4mix; do $V arms.py --dataset $D --run sub12 --arm $a --parallel 10; done
for a in B0L B0T B1 B2 B2t B2b8 B3 B4 B2q7 B3mix B4mix; do [ -f $R/$a/fine.json ] && $V judge.py --dataset $D --run sub12 --arm $a --parallel 8; done
for a in B1 B3 B4; do $V judge.py --dataset $D --run sub12 --arm $a --field long --parallel 8; done
$V score.py --dataset $D --run sub12
