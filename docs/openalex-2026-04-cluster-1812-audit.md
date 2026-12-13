# Forensic Audit: OpenAlex `2026-11` Cluster 1812 ("AI Governance Preprints", `tm=4`)

- **Bundle audited:** `/data2/hunt-lab/hexmap/live/openalex/bundles/2026-11`
- **Viewer link:** `http://gsv.local:8800/hunt-lab/hexmap-next/#map=openalex&bundle=2026-11&x=-932.304&y=-1304.294&z=2.991&tm=4`
- **Cluster:** `id = 1812`, Family `19` (*Mathematics & Communications*), `state = "new"`, `14,054` works across `131` cells (`1049345..1049475`)
- **Display name (`baked/design/names.json`):** `AI Governance Preprints`
- **Raw topic name (`clusters.json` & `baked/districts.json`):** `Cosmology and Gravitation Theories (2026-04)`

---

## Executive Summary

Clicking across the cells of cluster `1812` reveals wildly unrelated papers — AI governance policy briefs, Latin American cyberaddiction reports, clinical heart-rate-variability platforms, Uzbek green-energy venture finance, Oxford handbook chapters, and speculative E8/cosmology preprints — even though its map label reads **AI Governance Preprints**.

Four distinct mechanisms compound to create this mismatch:

1. **Single catch-all cluster for April's novel cells:** April (`2026-04`, `interior_1c` mode) spawned exactly `131` novel cells across the entire month and assigned all `131` into one new cluster (`1812`).
2. **80% Zenodo repository grab-bag:** `11,242` of `14,054` works (`80.0%`) carry `10.5281/zenodo.*` DOIs spanning **82 distinct dominant topics** and **15 distinct dominant fields**. Overall, **Physics and Astronomy** is the single largest field (`3,461` works, `24.6%`), not AI governance or computer science.
3. **1-hex-wide topological filament:** All `131` cells were laid out as an unbranched single-cell chain (`211.3 x 24.0` map units; internal hex neighbor degrees are strictly `{1: 2, 2: 129}`), creating a strong west-to-east semantic gradient across the strip (CS & Social Sciences in the west, Physics & Astronomy at `45.5%` in the east).
4. **Unshuffled cell-sampling bug in `design_names.py`:** `pipeline/hexmap/design_names.py` (`records()`, lines 58–73 & 103) iterates `np.flatnonzero(cl == k)` in `(r, q)` order without shuffling and breaks at `limit=400` (`67` cells at `per_cell=6`). For cluster `1812`, that sampled **only the western half of the filament** and never read a single cell from the eastern half before asking DeepSeek V4 Flash to name the whole region.

---

## 1. Geometry & Monthly Arrival Profile

| Metric | Value |
|---|---|
| Cell range in `cells.bin` | `1049345..1049475` (`131` cells) |
| Axial `(q, r)` extent | `q in [-133, -19]`, `r in [-886, -870]` |
| Map `(x, y)` extent | `x in [-997.66, -786.35]` (`211.31` units), `y in [-1329.00, -1305.00]` (`24.00` units) |
| Internal hex neighbor degree | `{1: 2, 2: 129}` (**100.0% degree <= 2**, strictly 1 hex wide) |
| Raw label anchor (`clusters.json`) | `[-997.661, -1329.0]` (western tip) |
| Surrounding base neighbors | *Video Compression and Coding* (west), *Statistical Inference* / *Least Squares* / *Sensor Fusion & Localization 2* (east/north) |

**Arrivals by month (`collection_mix`):**

| Month | Works | Share of cluster |
|---|---:|---:|
| `2026-04` (birth month) | 7,360 | 52.4% |
| `2026-05` | 1,621 | 11.5% |
| `2026-06` | 1,135 | 8.1% |
| `2026-07` | 818 | 5.8% |
| `2026-08` | 757 | 5.4% |
| `2026-09` | 676 | 4.8% |
| `2026-10` | 755 | 5.4% |
| `2026-11` | 932 | 6.6% |
| **Total** | **14,054** | **100.0%** |

Notice that once the `131` April cells existed as an outskirt attractor, every subsequent month from May through November continued docking `676` to `1,621` similar preprints onto it (`6,694` follow-on works total, `47.6%`).

### Sibling 2026 New Clusters with Similar Filament Geometry

Cluster `1812` is the most extreme case (`100.0%` degree <= 2), though three other `interior_1c` monthly clusters also exhibit partial 1-hex filamentation:

| Cluster ID | Name (`names.json`) | Works | Cells | Span (`x` by `y`) | Cells with degree <= 2 |
|---:|---|---:|---:|---:|---:|
| **1812** | **AI Governance Preprints (Apr)** | **14,054** | **131** | **211.3 x 24.0** | **100.0%** |
| 1817 | LLM Efficiency Preprints (Jul) | 8,750 | 102 | 104.8 x 27.0 | 60.8% |
| 1809 | Recursive Governance Preprints (Feb) | 10,448 | 88 | 70.1 x 25.5 | 45.5% |
| 1820 | Number Theory and Physics Preprints: Cosmology (Sep) | 12,192 | 145 | 114.3 x 22.5 | 37.2% |
| 1822 | Species Occurrence Datasets: Hymenoptera (Oct/Nov, `outskirt_new_island`) | 40,761 | 290 | 23.4 x 36.0 | 0.0% |

---

## 2. Full Content Audit Across All 131 Cells (`14,054` Works)

Scanning every record in `baked/info/` across `cells 1049345..1049475` shows why the cluster feels incoherent cell-to-cell: **its unifying signal is repository/preprint style rather than academic discipline.**

### DOI Prefix Concentration

| DOI Prefix | Works | Share | Typical Source |
|---|---:|---:|---|
| `10.5281` | 11,242 | 80.0% | Zenodo preprints, policy briefs, datasets, independent manuscripts |
| `(none)` | 730 | 5.2% | Unassigned DOI records (often Uzbek/regional journals & repositories) |
| `10.1093` | 317 | 2.3% | Oxford University Press handbook / encyclopedia chapters |
| `10.64643` | 257 | 1.8% | Indian open-access journal (*IJIRT*) |
| `10.3905` | 240 | 1.7% | Portfolio Management Research / finance briefs |
| `10.4324` | 171 | 1.2% | Routledge / Taylor & Francis book chapters |
| `10.1158` | 124 | 0.9% | AACR 2026 conference abstracts |
| All other prefixes | 973 | 6.9% | OSF (`10.17605`), De Gruyter (`10.1515`), Cambridge (`10.1017`), etc. |

### Overall Field Distribution (All 131 Cells)

Across the `131` cells there are **82 distinct cell-dominant topics** and **15 distinct cell-dominant fields**:

| Field | Works | Share |
|---|---:|---:|
| Physics and Astronomy | 3,461 | 24.63% |
| Computer Science | 1,936 | 13.78% |
| Social Sciences | 1,760 | 12.52% |
| `(none)` (untagged) | 1,012 | 7.20% |
| Economics, Econometrics and Finance | 718 | 5.11% |
| Mathematics | 669 | 4.76% |
| Engineering | 659 | 4.69% |
| Medicine | 621 | 4.42% |
| Arts and Humanities | 586 | 4.17% |
| Psychology | 499 | 3.55% |
| Neuroscience | 494 | 3.52% |
| Business, Management and Accounting | 338 | 2.41% |
| Other 14 fields | 1,301 | 9.26% |

**Top 6 overall OpenAlex topics:**
1. `(none)` — 1,012 (7.20%)
2. *Cosmology and Gravitation Theories* — 476 (3.39%)
3. *Particle physics theoretical and experimental studies* — 365 (2.60%)
4. *Noncommutative and Quantum Gravity Theories* — 329 (2.34%)
5. *Ethics and Social Impacts of AI* — 246 (1.75%)
6. *Embodied and Extended Cognition* — 234 (1.67%)

Notice that *Ethics and Social Impacts of AI* accounts for only **1.75%** of the cluster overall (`246` of `14,054` works).

### West-to-East Semantic Gradient Along the 211-Unit Filament

Sorting all `131` cells by `x` coordinate shows that DenseOn still ordered the filament smoothly by subject from west to east:

| Slice (sorted by `x`) | `x` range | Works | Top Fields |
|---|---|---:|---|
| **West third** (cells `0..43`) | `[-997.7, -937.0]` | 4,628 | Computer Science `23.8%`, Social Sciences `15.5%`, Untagged `10.6%`, Neuroscience `7.8%` |
| **Middle third** (cells `44..87`) | `[-935.3, -860.8]` | 4,064 | Physics & Astronomy `20.0%`, Computer Science `15.8%`, Social Sciences `13.7%`, Untagged `10.1%` |
| **East third** (cells `88..130`) | `[-859.1, -786.4]` | 5,362 | **Physics & Astronomy `45.5%`**, Social Sciences `9.1%`, Economics `8.5%`, Mathematics `6.9%` |

Sample cells stepping west to east illustrate the shift:

- `x = -963.0`, `cell 1049372` (`279` works, Social Sciences / Ethics & Social Impacts of AI): *"Governance at the Speed of Drift: A Policy Brief & Forensic Read"*
- `x = -949.2`, `cell 1049381` (`170` works, Medicine): *"Beyond Conventional Recovery: The MSPM-NASP Multimodal Platform"*
- `x = -907.6`, `cell 1049405` (`41` works, Social Sciences / School Choice): *"Education Spending Trends FY2023-FY2027 YTD"*
- `x = -886.8`, `cell 1049417` (`226` works, Physics / Quantum Gravity): *"Extensional Bi-Universality, Maximal Convergence, and Moduli in the Fractal Consistency Law"*
- `x = -841.8`, `cell 1049443` (`331` works, Physics / Cosmology): *"Gravity, Lorentz Symmetry, and Thermodynamics from Causal Pruning"*
- `x = -814.1`, `cell 1049459` (`411` works, Physics / Particle Physics): *"Topological Vortex Logic: Stable Winding States on the Three-Torus"*
- `x = -795.0`, `cell 1049470` (`546` works — **densest cell in the cluster**, Economics): *"YASHIL ENERGIYA SEKTORIDA VENCHUR INVESTITSIYALARINING RIVOJLANISHI..."* (344+ Uzbek green-energy & economics papers)

---

## 3. Root Cause of the Misleading Label (`pipeline/hexmap/design_names.py`)

In `baked/design/names.json`, the metadata saved for cluster `1812` shows what DeepSeek V4 Flash actually saw:

```json
{
  "id": 1812,
  "name": "AI Governance Preprints",
  "was": "Cosmology and Gravitation Theories (2026-04)",
  "covers": "Works on AI governance, sociotechnical systems, and institutional failure, many being preprints or reports from 2026.",
  "top_topic": null,
  "works": 14054,
  "topics": [
    ["Embodied and Extended Cognition", 0.139],
    ["Ethics and Social Impacts of AI", 0.111],
    ["Philosophy and Theoretical Science", 0.083],
    ["Mental Health Treatment and Access", 0.083],
    ["Scientific Computing and Data Management", 0.069]
  ]
}
```

Not a single cosmology or physics topic appears in that top-5 list, even though Physics and Astronomy is `24.6%` of the cluster. The cause is directly visible in `/home/enjalot/code/latent-hunt-lab/pipeline/hexmap/design_names.py`:

```python
# lines 58-73
def records(b: Bundle, cells, rng, per_cell=6, limit=400):
    ...
    for c in cells:
        ...
        for l in rng.choice(lines, min(per_cell, len(lines)), replace=False):
            out.append(json.loads(l))
        if len(out) >= limit:
            break
    return out

# line 103
recs = records(b, np.flatnonzero(cl == k), rng)
```

Because `cells.bin` is stored in `(cluster, r, q)` order, `np.flatnonzero(cl == 1812)` yields cells `1049345..1049475` sorted monotonically from west (`q = -133`) to east (`q = -19`). Iterating in order with `per_cell = 6` hits `limit = 400` after just **67 cells** — stopping dead in the middle of the filament (`x ≈ -895`). The entire eastern half (`cells 67..130`, containing the densest cells and the `45.5%` Physics & Astronomy + Uzbek Economics section) was never sampled.

DeepSeek V4 Flash therefore saw a western-tip sample dominated by *Embodied Cognition*, *Ethics and Social Impacts of AI*, and *Institutional Failure* preprints, and named the whole 211-unit strip `"AI Governance Preprints"`. Meanwhile, `baked/districts.json` (which still covers all `14,054` works in one district, `dist 32042`) retained its global plurality topic name: `Cosmology and Gravitation Theories`.

---

## 4. Concrete Fixes for Future Rebuilds

1. **Fix spatially biased sampling in `design_names.py` (immediate, 1-line fix):**
   Shuffle (or count-weighted sample) `cells` inside `records()` before iterating up to `limit=400`, e.g.:
   ```python
   for c in rng.permutation(cells):
   ```
   (Even better: weight cell sampling by `b.c['count'][cells]` or stratify across spatial quantiles so dense cells and all ends of elongated regions are represented proportionally.)
2. **Prevent 1-hex-wide filaments in `interior_1c` placement:**
   Investigate why `interior_1c` packed all `131` April cells (and `60.8%` of July `1817`, `45.5%` of Feb `1809`) into narrow 1-hex-wide strips instead of compact islands like October's `outskirt_new_island` clusters (`0.0%` degree <= 2).
3. **Split heterogeneous monthly novel drops into multiple clusters:**
   When a monthly surgery spawns `>= 100` novel cells whose internal topic entropy is high (here 82 dominant topics across 15 fields, 80% Zenodo), sub-clustering the novel cells before assigning region IDs (e.g. splitting western AI/social preprints from eastern physics preprints and Uzbek economics) would keep both the geometry and the region labels coherent.
