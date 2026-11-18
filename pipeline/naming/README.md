# pipeline/naming — one way to name any grouping of images

Names come from looking at images, not from a phrase list. The same three steps work for any labelling
(clusters of a bundle, EVoC cores, MONET containers): the input is just a label per image.

```
sample.py   labels -> per group: 12 images (8 nearest the group's MEDIAN vector, 4 drawn at random from the rest),
            one contact sheet, and the group's 5 nearest groups                      CPU, no network
caption.py  contact sheet -> a short structured description, by a vision model      one call per group
name.py     description + the neighbours' descriptions -> a 2-4 word name that tells the group apart
            from its neighbours, then a pass that renames any exact duplicates       one call per group
```

Everything lands in one run directory, `gsv:/data2/hunt-lab/naming/<run>/`:
`samples.json`, `sheets/<id>.jpg`, `captions/<id>.json`, `names.json`.

`names.json` is the standard the prototypes read:
`{ dataset, labels, groups: [{ id, count, name, description, caption, rows, neighbours }], models }`.

Run (British Library, EVoC cores):
```
V=/data2/hunt-lab/cluster/venv/bin/python
$V sample.py  --labels /data2/hunt-lab/cluster/work/names/core_of_image.i32.npy --run bl-cores
$V caption.py --run bl-cores [--provider openai|anthropic] [--model ...]
$V name.py    --run bl-cores [--provider ...]
```
Both model steps are resumable (one file per group). `llm.py` holds the two providers: `openai` (default, `gpt-5.4-mini`,
reads `OPENAI_API_KEY`) and `anthropic` (`claude-haiku-5-5`, reads `ANTHROPIC_API_KEY`).
The contact sheets are sent to that provider: only run it on images that may leave the machine.
Datasets: `bl` is wired (thumbnails and vectors through `pipeline/cluster/common.py`). MONET needs an adapter
in `sample.py` (`DATASETS`): its vectors, a thumbnail reader, and N.
