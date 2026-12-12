# ShuffleSnap data experiments

Run from here with the existing ShuffleSnap NumPy and Pillow environment. These programs use the CPU. The web client lives in `visualizer/shufflesnap`.

## A bounded native-page trial

`python pages.py --out /path/to/private/sample` reproduces the original patch and placement statistics in sample-results.json. `members.py` resolves the stored byte range through the original shard index and requires an exact source-hex member match.

`python pilot.py --out /data2/hunt-lab/hexmap/shufflesnap/tiled/monet104m/pilot-v1` builds four 64×64 patches on the lab data machine. Every payload is compared by SHA-256 and full source ID on readback. The 16,384 images occupy 43,292,432 bytes including per-page headers, plus four directories and a small index. The source blobs and the pyramid stay unchanged.

The optional index.json gives each patch's top left cell, key and shard byte size. For each 4×4 page, read adjacent little-endian uint32 offsets from key.idx (257 entries in row-major page order) and use a single inclusive range through end−1 from key.bin. Each page starts with ASCII SSP1, two uint32 grid coordinates and two uint16 dimensions. Each of 16 records is a uint32 source ref, byte offset relative to the image payload, and length. The payload begins at byte 208. The client validates the ranges, coordinates and directory before decoding. Up to 48 encoded pages are reused. Inspection remains on the original source metadata path.

[Try a patch](https://hexmap.lab.enjalot.org/shufflesnap/?pages=1#map=monet104m&cx=4992&cy=4992&tp=128) or remove the query for the direct path. Outside the patches, when a page fails or on an isolated pick, the original Range reader works independently. The pilot is opt-in.

Run `node measure.cjs` on Studio with playwright-core on NODE_PATH. The 15×9 viewport starts at four different locations, each in fresh Chrome contexts. The attached pilot-results.jsonl counts actual HTTP 206 responses including the cold directory, excluding whole-file requests such as the pilot index. All four page views reduced 144 reads to 13. Native bytes rose by about 35–47%. The visible canvas crop matched pixel for pixel, including when we made the server ignore the page ranges. The time until all 135 native images were cached was 657–721 ms direct and 664–679 ms packed. The viewer limits admission to four images per frame. This small LAN test supports request reduction, with no convincing latency win. Test on a higher-latency link and evaluate incremental storage before a full rollout.
