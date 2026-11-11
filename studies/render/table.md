| study | variant | atlas | WebP | KTX2 | GPU (ETC2 / RGBA8, with mips) | draws | tris @200 | ms @200 | tris @2,000 | ms @2,000 |
|---|---|---|---|---|---|---|---|---|---|---|
| Cube mosaic | n=2 · same on all faces | 4096² | 1.7 MB | – | 10.7 MB / 85.3 MB | 1 | 2,400 | 41.8 | 24,000 | 46.6 |
| Cube mosaic | n=4 · same on all faces | 4096² | 2.1 MB | 1.6 MB | 10.7 MB / 85.3 MB | 1 | 2,400 | 41.1 | 24,000 | 44.9 |
| Cube mosaic | n=8 · same on all faces | 4096² | 2.4 MB | – | 10.7 MB / 85.3 MB | 1 | 2,400 | 41.6 | 24,000 | 47.7 |
| Cube mosaic | n=16 · same on all faces | 4096² | 2.7 MB | – | 10.7 MB / 85.3 MB | 1 | 2,400 | 65.3 | 24,000 | 65.1 |
| Cube mosaic | n=4 · six different samples | 4096² | 3.8 MB | – | 10.7 MB / 85.3 MB | 1 | 2,400 | 41.8 | 24,000 | 47.2 |
| Cube mosaic | n=4 · each face shows its side | 4096² | 3.8 MB | 2.5 MB | 10.7 MB / 85.3 MB | 1 | 2,400 | 43.4 | 24,000 | 47.5 |
| Cube mosaic | budget 2048² · n=4 at 32 px | 2048² | 625 KB | 453 KB | 2.7 MB / 21.3 MB | 1 | 2,400 | 41.4 | 24,000 | 45.4 |
| Cube mosaic | budget 2048² · six faces, n=4 at 16 px | 2048² | 1.1 MB | 655 KB | 2.7 MB / 21.3 MB | 1 | 2,400 | 41.2 | 24,000 | 47.1 |
| Cube mosaic | budget 2048² · six faces, n=2 at 32 px | 2048² | 981 KB | 657 KB | 2.7 MB / 21.3 MB | 1 | 2,400 | 41.2 | 24,000 | 47.6 |
| Glass block | 8 billboards per block | 4096² | 2.2 MB | 1.6 MB | 10.7 MB / 85.3 MB | 3 | 5,600 | 106.5 | 56,000 | 269.8 |
| Glass block | 20 billboards per block | 4096² | 2.2 MB | 1.6 MB | 10.7 MB / 85.3 MB | 3 | 10,400 | 130.9 | 104,000 | 525.7 |
| Interior mapping | one tile per block | 4096² | 2.2 MB | 1.6 MB | 10.7 MB / 85.3 MB | 1 | 2,400 | 76 | 24,000 | 72.6 |
| Interior mapping | six tiles (walls differ) | 4096² | 3.8 MB | 2.5 MB | 10.7 MB / 85.3 MB | 1 | 2,400 | 78.5 | 24,000 | 71.4 |
| Interior mapping | budget 2048² tile | 2048² | 625 KB | 453 KB | 2.7 MB / 21.3 MB | 1 | 2,400 | 70.1 | 24,000 | 69.9 |
| Cluster shape | sphere · cubemap mosaic | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 58.7 | 864,000 | 234 |
| Cluster shape | sphere · six-face mosaic | 4096² | 3.4 MB | 2.4 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 52 | 864,000 | 221.1 |
| Cluster shape | sphere · triplanar | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 128.5 | 864,000 | 481.7 |
| Cluster shape | ellipsoid · cubemap mosaic | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 49.3 | 864,000 | 227.7 |
| Cluster shape | rounded cube | 4096² | 3.4 MB | 2.4 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 96 | 864,000 | 349.2 |
| Cluster shape | low-poly blob | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 21,600 | 45 | 216,000 | 103.5 |
| Cluster shape | impostor disc | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 400 | 27 | 4,000 | 31.4 |
| Cluster shape | cell · membrane, motes, nucleus | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 3 | 172,800 | 192.3 | 1,728,000 | 884.8 |
| LOD stack | grid blocks | 4096² | (same atlas) | | | 4 | 8,800 | 81.1 | 88,000 | 427.1 |
| LOD stack | cluster cells | 4096² | (same atlas) | | | 4 | 176,800 | 144.3 | 1,768,000 | 1000.3 |
