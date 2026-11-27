# Icons track: what stands for a cluster of text (2026-11-27)

Gallery: `http://gsv.local:8800/hunt-lab/text-lab/icons/` (static, `gsv:~/.agent/hunt-lab/text-lab/icons/`).
Code: `pipeline/icons/`, page source `proto/text-lab/icons/`. Data: `gsv:/data2/hunt-lab/text/icons/` (README there).
Score tables: `scores.md` / `scores.json` in this folder. CPU only. Language-model spend: **$3.41 of the $4 cap**
(7,865 calls, Haiku through OpenRouter; ledger `gsv:/data2/hunt-lab/text/icons/llm/cost.json`).

## Recommendation

- **Source: a pool of three sets that are all one-colour filled shapes**: game-icons.net (4,118 pictograms),
  Noto Emoji monochrome font (1,372 single-code-point glyphs) and Material Symbols (3,945). 9,435 icons.
- **Picking: embedding retrieves 30, Haiku picks one (plus two alternates and a modifier), then siblings are
  de-duplicated** (a cluster whose icon is already used by one of its 5 nearest takes its first free alternate).
  About $0.00015 per cluster.
- **Show the modifier as a small second icon where siblings need telling apart** (pairs are the most guessable arm).
- **When the model's own fit is under 2 of 3 (7.5% of sub-containers, 6% of fine nodes), do not show an icon**: use
  the monogram or the field glyph.

## Test set

No naming-track names existed during the run, so clusters are the OpenAlex search-map cut `s5b` `L-skel-cos p1 q0`
with their label-made signs: 152 containers (all used; the level has fewer than the 300 asked), 2,003 sub-containers
(panel: all 313 sub-containers of 27 random containers), and the 4,516 OpenAlex topic names as a stand-in for fine
names (panel: all 301 topics of 16 random subfields). Panels are whole families so that "nearest siblings" are in the panel.

## 1. Sources

| set | icons | licence | duty | subfields matched (245) | topics matched (4,516) | Wikipedia vital (999) |
| --- | ---: | --- | --- | ---: | ---: | ---: |
| game-icons.net | 4,118 (+121 abstract shapes) | CC BY 3.0 (2 authors CC0) | credit every author used | 69% | 39% | 77% |
| Noto Emoji mono font | 1,372 | SIL OFL 1.1 | keep licence text | 49% | 24% | 63% |
| Material Symbols | 3,945 | Apache 2.0 | keep licence text | 86% | 56% | 72% |
| pool of the three | 9,435 | | | 91% | 71% | 86% |
| OpenMoji black | 1,974 | CC BY-SA 4.0 | credit; share-alike on changed drawings | 56% | 27% | 65% |
| Tabler | 5,131 | MIT | keep notice | 51% | 31% | 69% |
| Lucide | 2,436 | ISC | keep notice | 48% | 27% | 64% |
| Phosphor | 1,434 | MIT | keep notice | 50% | 23% | 59% |
| Font Awesome Free solid | 1,422 | CC BY 4.0 | credit | 47% | 21% | 67% |
| Health Icons | 776 | CC0 | none | 78% | 45% | 57% |
| Bioicons | 2,773 | per icon: CC0 442, CC BY 2,253, CC BY-SA 39, MIT 39 | per-icon credit | 66% | 46% | 53% |
| Reactome icon library | 2,571 | CC BY 4.0 | credit Reactome + designer | 45% | 27% | 40% |

"Matched" = the best icon's text has cosine at least 0.70 with the probe term (bge-small, better of name-only and
name + tags). It is a loose retrieval measure, not a judgement of the drawing; the judged numbers are in section 3.

- All licences permit use in the game with the duties above. **OpenMoji's share-alike** would put a re-drawn atlas
  under CC BY-SA; avoid it unless that is acceptable. **Bioicons and Reactome are multi-colour illustrations**
  (cells, proteins, lab ware): licences fit with per-icon credit, but they do not fit "few colours, simple" and
  Reactome's subjects are 56% named proteins. Not used.
- game-icons has no tags in its repository (the site did not resolve from gsv); retrieval uses names only.
- Noto's colour SVGs are no longer in the repository's main branch; only the monochrome font was used.
- Interface sets (Lucide, Phosphor, Tabler, Font Awesome) are the weakest on science subjects.

## 2 and 3. Picking methods and scores

Judge: Haiku. Coverage = icon rated 2 or 3 of 3 for the cluster. Differs = icon not used by any of the 5 nearest
siblings. Guess = five-way choice from the icon's NAME (chance 20%); "seen" = the same choice from the DRAWING (96 px,
150 clusters a level). Sub-containers, N = 313:

| method (pool unless said) | coverage | differs | distinct icons | guess vs random | guess vs siblings | seen vs random | seen vs siblings |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| (a) embedding match | 58% | 50% | 122 | 89% | 58% | 84% | |
| (b) model picks from 30 | 84% | 71% | 200 | 97% | 73% | | |
| (b) + sibling de-duplication (recommended) | 80% | 96% | 228 | 96% | 75% | 94% | 72% |
| (b) siblings picked together in one call | 81% | 88% | 231 | 95% | 76% | | |
| (c) model writes emoji | 75% | 70% | 159 | 90% | 70% | 95% | 77% |
| (d) pair: pick + modifier | 89% | 97% | 305 | 99% | 82% | | |
| (d) pair: field icon + pick | 80% | 75% | 238 | 96% | 68% | | |
| (b) game-icons only | 81% | 74% | 190 | 94% | 71% | 93% | 79% |
| (b) Noto only | 83% | 70% | 157 | 94% | 69% | 95% | |
| (b) Material only | 73% | 64% | 161 | 95% | 66% | 87% | |
| (b) Tabler only | 81% | 71% | 175 | 95% | 71% | 96% | |

Containers (N = 152), recommended method: coverage 90%, differs 99%, 137 icons, guess 97% / 93%, seen 91% / 89%.
Topic names (N = 301): coverage 77%, differs 98%, 232 icons, guess 94% / 79%, seen 93% / 76%. All arms: `scores.md`.

- **The picking method matters more than the source.** Embedding alone: 58% guessed among siblings; any model pick:
  66 to 73%. Between sources with the same method the spread is 7 points, inside the noise of N = 313 (about ± 5).
- **Seeing the drawing gives about the same result as reading its name** (72% against 75%), so name-based picking is
  mostly sound. Exceptions are in the failures below.
- **A prefix icon for the field does not help** (68%); a modifier chosen for the cluster does (82%).
- **Emoji written directly are as guessable as the pool but repeat more** (159 distinct icons against 228).
- **With the naming track's `icon_hint` words** (interim run of 12 containers, 137 sub-containers, judged from the
  drawing against four siblings): matching the hint words to icon names with no model call 65%; model pick from a
  shortlist built from the hints 80%. On 150 fine nodes, hints alone: 65%.

## Failure classes

1. **Abstract fields get symbols, not depictions.** The share of icons the judge calls a direct depiction is 17%
   in abstract fields against 56% elsewhere (containers; n = 41 / 111), and coverage 76% against 95%. Business,
   management and accounting is worst (4 of 7 sub-containers rated 0 or 1). Five-way guessing does NOT show a gap
   (82% against 73%), because scales, coins and columns are still told apart from four alternatives. A free
   "what is this?" test was not run.
2. **Names that mean something else.** "cancer" is the zodiac crab in both Noto and game-icons; the model gave it
   to oncology (510 fine nodes before a block-list of zodiac names). Found by looking at the page. More may exist.
3. **Mixed clusters.** Signs such as "Economics and Econometrics (Diverse Scientific and Economic Studies; Magnetic
   confinement fusion research)" have no subject; this is a naming problem ("Magnetic confinement fusion research"
   is a catch-all OpenAlex topic: its "magnet" icon lands on 397 fine nodes).
4. **Near-miss look-alikes for species and compounds** (Piperaceae → bell pepper, Psidium guajava → mango).
5. **Named entities with no picture** (a protein, a method): the pick falls back to "dna" or "microscope".
6. **Sibling crowding at the fine level**: 27% of fine picks from hints collided with a sibling and were moved to an
   alternate.

What to do in abstract fields and for weak picks: the page mocks a **monogram** (initials), a **field glyph + initials**
(∑ § ¶ % ψ σ in the domain colour) and a **field swatch** (four domain colours; pattern family = field, pattern scale and
angle = largest subfield). game-icons' 121 unnamed abstract shapes could serve as patterns; not tried.

## 4. Previews with no drawing

On every card of the page: monogram, field swatch, ring of subfield shares, share bars, word shape (letters as
blocks), contents (five sub-names at 6 px with share ticks), plus the two-icon pair. No scores: they were not judged
by a model; they are for the owner's eye. My reading: the monogram and the swatch survive at cube-cell size; ring,
bars, word shape and contents need about 50 px and say "how mixed" more than "what".

## 5. Atlas

`gsv:/data2/hunt-lab/text/icons/atlas/` (README there; the render track loads `all/`).

| for | uses | distinct icons | distance field PNG | bitmap 64 | bitmap 32 | manifest (gzip) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 152 containers | 152 | 137 | 311 KB (1024²) | 77 KB | 33 KB | 35 KB (6 KB) |
| + 2,003 sub-containers | 2,155 | 814 | 1.77 MB (2048²) | 420 KB | 183 KB | 211 KB (31 KB) |
| + 32,552 fine nodes | 34,707 | 1,538 | 3.40 MB (4096²) | 782 KB | 344 KB | 405 KB (60 KB) |

- **Reuse is heavy at the fine level**: 32,552 nodes use 1,370 icons (24 uses each); 492 icons cover 80% of nodes.
  Fine nodes took the icon of their majority OpenAlex topic, which understates variety compared with real fine names
  (the interim naming run: 2,620 fine nodes → 577 icons, 4.5 uses each).
- The distance field is about 4.4 times the bytes of the 64 px bitmap at these settings (40 px em, 6 px range).
- In the WebGL panels (software GL): at 12 and 16 px all three atlases are equally soft; at 48 px and on the near
  cube the 32 px bitmap blurs, the 64 px bitmap holds, the distance field stays sharp at any size. Tilted 55° all
  three read. Fine line icons (Material outlines) fade below 16 px; solid silhouettes (game-icons) survive.

## Not done / not checked

- Naming-track final names did not exist by the end of the run (`/data2/hunt-lab/text/naming/<dataset>/final/`);
  the rerun is one command: `HF_HOME=/data/hf python pipeline/icons/names.py <dataset> <final dir> --llm top,sub`,
  then `final.py atlas` adapted to those picks. $0.59 of budget is left: enough for OpenAlex containers +
  sub-containers by model (about $0.27); fine nodes would use the hint match (no cost) unless more budget is given
  (31,445 fine nodes by model: about $4.70).
- Wikipedia: no clusters with names yet, so nothing was run on it; the Wikipedia vital-1,000 probe is the only
  general-knowledge evidence (pool matches 86%).
- The judge is the same model family as the picker. No human guessability test.
- Pairs and the no-drawing previews were not judged from drawings.
- Real GPU rendering not checked (software GL only).
