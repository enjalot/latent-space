#!/bin/bash
# The whole hierarchy of one dataset with the chosen arm (B3mix): fine names by the local model, sub / top names and the
# top-down pass by the hosted model, then the sign-length fix and the delivered files; the delivered names are judged on the
# full-hierarchy panel.   run_full.sh <dataset>     (needs packs/full from: prep.py --dataset <dataset> --run full --tops all)
cd "$(dirname "$0")"; eval "$(python3 ../settings.py text env)"   # TEXT_PYTHON, TEXT_NAMING, TEXT_WORLDS: environment, else configs/text.toml
V=$TEXT_PYTHON; D=$1
until [ -f $TEXT_NAMING/$D/packs/full/panel.json ]; do sleep 30; done
$V arms.py --dataset $D --run full --arm B2q7 --parallel 8 || exit 1
$V arms.py --dataset $D --run full --arm B3mix --parallel 10 || exit 1
$V finish.py --dataset $D --run full --arm B3mix || exit 1
$V ceiling.py --dataset $D --run full
$V judge.py --dataset $D --run full --arm FINAL --parallel 12
$V score.py --dataset $D --run full --arms B2q7,B3mix,FINAL
