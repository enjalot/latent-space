# visualizer/text — flyable text worlds (OpenAlex, Wikipedia)

A copy of the 3D viewer (`../world3d/`) that loads the two text worlds, with every picture replaced by colour and text:
signs and bands outside a cluster, icons and titles on the cells inside, a card and a list for the passages. What it
does, the URL options and the screenshots: `studies/text/proto/README.md`. Plain ES modules, no build step.

- `shared` and `assets` link to `../world3d/` (the same three.js modules and ship model); `textlib/` (the field-atlas
  text library) and `texttiles.js` (the text tiles loader, format in `experiments/text-lab/pack/README.md`) live here.
- Data is read from `/hunt-lab/data/text/` on the same host, so for now it runs only beside the LAN data
  (`gsv:/data2/hunt-lab/text/`); there is no public release of the text worlds.
- Sidecar builders: `pipeline/textworld/build_{names,icons,iconpicks}.py`.

```
./deploy.sh                                     # copies to ~/.agent/hunt-lab/text-proto/ -> http://gsv.local:8800/hunt-lab/text-proto/
source ~/.nvm/nvm.sh && node shots.mjs jobs.json   # scripted flights, job format in ../world3d/shots.mjs
```
