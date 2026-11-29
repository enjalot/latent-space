# Naming text clusters from the fine nodes up (2026-11-27)

Owner's ask: "explore better naming by using the fine centroids and going up the chain", on OpenAlex and Wikipedia.
Names go on signs in a 3D world: short, legible, and able to tell neighbours apart.

- Page: `http://gsv.local:8800/hunt-lab/text-lab/naming/` (source `pipeline/textnaming/page/`, served from `gsv:~/.agent/hunt-lab/text-lab/naming/`).
- Delivered names: `gsv:/data2/hunt-lab/text/naming/<openalex|wikipedia>/final/names.{fine,sub,top}.json` (+ `README.md` with the schema).
- Code: `pipeline/textnaming/` (`prep.py` -> `arms.py` -> `judge.py` -> `score.py` -> `finish.py`; `report.py` prints the tables below).
- Data, packs, every arm's names, caches, call ledger: `gsv:/data2/hunt-lab/text/naming/` (README there).

## What was compared

Input: the worlds track's hierarchy, fine -> sub -> top. OpenAlex 31,445 / 1,662 / 139 nodes over 18,273,675 titles;
Wikipedia 15,055 / 1,852 / 143 nodes over a 4,000,000-passage sample.
All arms ran on the **same 12 containers per dataset with everything under them** (run `sub12`: three seed containers far apart
by mean vector, each with its 3 nearest; OpenAlex 2,622 fine / 141 sub / 12 top, Wikipedia 1,560 / 195 / 12).

Every record is `{name, long, keywords, icon_hint}`: `name` is the sign (asked for at most 3 words and 24 characters), `long` one
line, `icon_hint` 2 or 3 drawable nouns. Namer: `anthropic/claude-haiku-5.5` through OpenRouter (reasoning off), or local
`qwen2.5` 7b / 32b through ollama.

| arm | what it does |
| --- | --- |
| B0 label majority | OpenAlex only, no model: s5b's rule (topic if >= 50%, else subfield if >= 50%, else the 2 or 3 largest subfields) |
| B0 key terms | no model: the two top class-TF-IDF terms of the node's titles |
| B1 top-down direct | today's image method moved to text, at every level: 8 items nearest the node's median vector + 12 random, key terms, and the 5 nearest nodes' key terms and 3 titles each |
| B2 bottom-up | fine node from its 20 items + key terms (no neighbours); sub-container from its children's names and long lines with their shares; container from its sub-containers' |
| B2 + 6 titles | as B2, sub and top also see 6 items |
| B2, 8 per call | as B2, fine nodes named 8 siblings per call |
| B3 | B2, then top-down: containers revisited against their nearest containers; then each sibling group is renamed in one call under its parent's final name ("no two alike, do not repeat the parent, keep a good draft") |
| B4 | B3, then test and repair: the namer files 6 of the node's own items under the node's or its 4 neighbours' signs; nodes that lose 3 or more are renamed seeing the confusion |
| local | B2 with qwen2.5 7b at every level; 32b at the fine level only |
| B3mix | fine by local 7b, sub / top and the top-down pass by the hosted model. **The delivered arm.** |

## How it was scored

- **Discrimination.** A held-out item (a tenth of all rows is never shown to a namer) of node X, with the signs of X and its 4
  nearest nodes of the same level, shuffled; the judge picks one. 1,200 items per level, the same for every arm. Chance 20%, one
  standard error about 1.4 points. Judge: `google/gemini-2.5-flash-lite`, temperature 0, blind to the arm. A check with Haiku as
  judge on three arms gave the same numbers within 0.5 point (OpenAlex fine: B1 53.8, B3 51.9, key terms 49.3).
- **Vectors alone**: the same panel answered by nearest node mean vector, no names. This is what the clusters themselves allow.
- **Reads as a name**: the judge says whether a general reader would understand the sign (300 signs per level and arm).
- **Label agreement** (OpenAlex): by the judge model, not by embedding similarity. On nodes where one topic or subfield holds
  at least half the works, the sign is graded 2 same subject / 1 related / 0 different.
- **Duplicates**: same sign as a sibling (case-insensitive); **holds parent words**: the sign contains every content word of its parent's sign.
- **Length**: share over 24 characters, share over 3 words ("&" not counted).
- **Cost**: from the call ledger; dollars per 1,000 nodes include the arms an arm is built on.
- **Stability**: 200 fine nodes named again from a second sample of items.

## Scores

Tables are printed by `pipeline/textnaming/report.py` from `runs/<run>/scores.json`. Three numbers in a cell are fine / sub / top.
On the whole-hierarchy runs only the delivered names were judged (a new panel of 1,200 items per level drawn over all nodes; a
node's 4 distractors are its nearest nodes anywhere, so that panel is a little harder than the subtree's).

### OpenAlex, comparison subtree: 2,622 fine / 141 sub / 12 top nodes

Picked right = judge accuracy on the sign, % (chance 20; one standard error about 1.4). Columns fine / sub / top.

| arm | picked right, sign | picked right, long line | reads as a name | same as a sibling | holds parent words | over 24 chars | over 3 words | $ per 1,000 nodes | call seconds per 1,000 fine |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: |
| B0 label majority | 25.8 / 27.6 / 39.2 | · | 99 / 98 / 100 | 57.6 / 42.5 / 16.7 | 37.1 / 54.6 / · | 77 / 70 / 50 | 71 / 57 / 42 | 0 | · |
| B0 key terms (TF-IDF) | 49.7 / 42.6 / 49.7 | · | 49 / 67 / 58 | 2.7 / 0.0 / 0.0 | 2.8 / 0.0 / · | 53 / 18 / 0 | 37 / 6 / 0 | 0 | · |
| B1 top-down direct | 53.2 / 48.3 / 57.3 | 60.4 / 54.2 / 59.0 | 90 / 96 / 100 | 1.9 / 1.4 / 0.0 | 1.4 / 1.4 / · | 22 / 21 / 17 | 7 / 4 / 0 | 0.24 / 0.25 / 0.40 | 1004 |
| B2 bottom-up | 50.2 / 47.8 / 57.4 | · | 94 / 98 / 100 | 7.2 / 6.4 / 0.0 | 3.4 / 5.0 / · | 13 / 9 / 8 | 4 / 1 / 0 | 0.17 / 0.18 / 0.15 | 955 |
| B2 + 6 titles above fine | 50.2 / 48.2 / 54.6 | · | 94 / 99 / 100 | 7.2 / 1.4 / 0.0 | 3.5 / 2.8 / · | 13 / 13 / 0 | 4 / 2 / 0 | 0.17 / 0.20 / 0.18 | 955 |
| B2, fine 8 per call | 50.2 / 46.8 / 56.6 | · | 93 / 100 / 100 | 2.4 / 2.8 / 0.0 | 0.5 / 0.0 / · | 19 / 16 / 17 | 5 / 1 / 0 | 0.11 / 0.17 / 0.15 | 605 |
| B3 bottom-up + top-down | 52.2 / 50.7 / 62.2 | 56.2 / 58.9 / 64.5 | 90 / 94 / 92 | 0.0 / 0.0 / 0.0 | 0.2 / 0.0 / · | 21 / 27 / 17 | 6 / 3 / 0 | 0.25 / 0.26 / 0.43 | 1347 |
| B4 = B3 + test and repair | 51.7 / 48.2 / 58.4 | 56.4 / 56.6 / 65.1 | 90 / 93 / 92 | 0.2 / 0.0 / 0.0 | 0.5 / 0.0 / · | 20 / 23 / 17 | 7 / 3 / 0 | 0.44 / 0.47 / 0.58 | 2830 |
| B2, local 7b throughout | 49.2 / 45.9 / 48.9 | · | 88 / 98 / 100 | 5.1 / 0.0 / 0.0 | 2.2 / 1.4 / · | 13 / 20 / 33 | 2 / 3 / 0 | 0.00 / 0.00 / 0.00 | 2190 |
| B2 fine, local 32b | 49.3 / · / · | · | 94 / · / · | 7.1 / · / · | · / · / · | 13 / · / · | 0 / · / · | 0.00 / · / · | 7765 |
| B3, local 7b fine + hosted above | 50.5 / 50.9 / 57.5 | · | 86 / 92 / 100 | 0.0 / 0.0 / 0.0 | 0.1 / 0.0 / · | 17 / 30 / 17 | 4 / 6 / 0 | 0.03 / 0.19 / 0.30 | 2391 |
| B4 on B3mix | 50.0 / 49.2 / 57.0 | · | 86 / 94 / 100 | 0.3 / 0.0 / 0.0 | 0.5 / 0.0 / · | 17 / 19 / 25 | 6 / 4 / 0 | 0.23 / 0.40 / 0.49 | 3841 |
| B3 bottom-up + top-down, sign + 4 key terms | 58.4 / 57.0 / 67.2 | | | | | | | | |
| *vectors alone (nearest node mean)* | 83.4 / 74.0 / 80.1 | | | | | | | | |

Label agreement at the fine level (nodes where one OpenAlex topic or subfield holds at least half the works; graded by the judge model, not by embedding similarity):

| arm | nodes | sign names the same subject % | same or related % |
| --- | ---: | ---: | ---: |
| B0 key terms (TF-IDF) | 1,071 | 45.1 | 98.9 |
| B1 top-down direct | 1,072 | 37.3 | 99.9 |
| B2 bottom-up | 1,067 | 43.1 | 99.9 |
| B2 + 6 titles above fine | 1,067 | 43.1 | 99.9 |
| B2, fine 8 per call | 1,072 | 37.8 | 99.8 |
| B3 bottom-up + top-down | 1,067 | 33.7 | 99.6 |
| B4 = B3 + test and repair | 1,067 | 34.0 | 99.4 |
| B2, local 7b throughout | 1,071 | 38.5 | 99.7 |
| B2 fine, local 32b | 1,072 | 39.2 | 99.7 |
| B3, local 7b fine + hosted above | 1,071 | 33.3 | 99.6 |
| B4 on B3mix | 1,071 | 33.6 | 99.6 |

Stability (fine nodes named again from a second sample of items):

| arm | nodes | identical sign % | same meaning (judge) % |
| --- | ---: | ---: | ---: |
| B2 bottom-up | 200 | 52.5 | 81.5 |
| B2, local 7b throughout | 200 | 55.5 | 80.0 |

- B1 top-down direct, fine level per 1,000 nodes: 1,004 calls, 1,808,933 tokens in, 119,307 out, $0.240, 1,004 call seconds.
- B2 bottom-up, fine level per 1,000 nodes: 1,015 calls, 1,119,718 tokens in, 118,073 out, $0.171, 955 call seconds.
- B2, fine 8 per call, fine level per 1,000 nodes: 146 calls, 525,418 tokens in, 117,763 out, $0.111, 605 call seconds.
- B3 bottom-up + top-down, fine level per 1,000 nodes: 1,138 calls, 1,338,549 tokens in, 224,030 out, $0.246, 1,347 call seconds.
- B3, local 7b fine + hosted above, fine level per 1,000 nodes: 1,120 calls, 829,026 tokens in, 110,541 out, $0.033, 2,391 call seconds.
- B4 = B3 + test and repair, fine level per 1,000 nodes: 2,889 calls, 2,742,408 tokens in, 339,090 out, $0.444, 2,830 call seconds.

### OpenAlex, the whole hierarchy (delivered names): 31,445 fine / 1,662 sub / 139 top nodes

Picked right = judge accuracy on the sign, % (chance 20; one standard error about 1.4). Columns fine / sub / top.

| arm | picked right, sign | picked right, long line | reads as a name | same as a sibling | holds parent words | over 24 chars | over 3 words | $ per 1,000 nodes | call seconds per 1,000 fine |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: |
| B3, local 7b fine + hosted above | · / · / · | · | 79 / 94 / 100 | 0.1 / 0.0 / 1.4 | 0.3 / 0.1 / · | 18 / 24 / 19 | 4 / 5 / 5 | 0.03 / 0.19 / 0.29 | 2253 |
| delivered (B3mix + length fix) | 48.1 / 48.2 / 55.8 | · | 74 / 94 / 100 | 0.3 / 0.0 / 0.0 | 0.4 / 0.1 / · | 4 / 6 / 5 | 1 / 1 / 0 | 0 | · |
| *vectors alone (nearest node mean)* | 81.4 / 71.9 / 76.8 | | | | | | | | |

Label agreement at the fine level (nodes where one OpenAlex topic or subfield holds at least half the works; graded by the judge model, not by embedding similarity):

| arm | nodes | sign names the same subject % | same or related % |
| --- | ---: | ---: | ---: |
| B3, local 7b fine + hosted above | 1,500 | 41.8 | 99.7 |
| delivered (B3mix + length fix) | 1,500 | 39.9 | 99.5 |


### Wikipedia, comparison subtree: 1,560 fine / 195 sub / 12 top nodes

Picked right = judge accuracy on the sign, % (chance 20; one standard error about 1.4). Columns fine / sub / top.

| arm | picked right, sign | picked right, long line | reads as a name | same as a sibling | holds parent words | over 24 chars | over 3 words | $ per 1,000 nodes | call seconds per 1,000 fine |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: |
| B0 key terms (TF-IDF) | 41.1 / 38.1 / 39.4 | · | 41 / 44 / 50 | 3.1 / 2.1 / 0.0 | 6.2 / 1.5 / · | 24 / 15 / 25 | 24 / 16 / 8 | 0 | · |
| B1 top-down direct | 40.7 / 39.7 / 38.0 | 44.2 / 42.7 / 44.2 | 93 / 97 / 100 | 4.5 / 4.1 / 0.0 | 5.1 / 2.1 / · | 14 / 14 / 8 | 8 / 7 / 0 | 0.36 / 0.36 / 0.36 | 1044 |
| B2 bottom-up | 36.2 / 37.4 / 41.7 | · | 92 / 97 / 100 | 8.3 / 6.2 / 0.0 | 7.0 / 2.6 / · | 11 / 12 / 8 | 7 / 3 / 0 | 0.29 / 0.13 / 0.17 | 1046 |
| B3 bottom-up + top-down | 41.3 / 41.7 / 47.5 | 43.4 / 42.2 / 51.8 | 87 / 91 / 100 | 0.0 / 0.0 / 0.0 | 0.1 / 0.0 / · | 12 / 15 / 8 | 6 / 7 / 0 | 0.33 / 0.17 / 0.35 | 1277 |
| B2, local 7b throughout | 38.5 / 32.3 / 36.8 | · | 85 / 94 / 100 | 6.7 / 5.6 / 0.0 | 1.5 / 1.0 / · | 4 / 11 / 8 | 2 / 1 / 0 | 0.00 / 0.00 / 0.00 | 3354 |
| B3, local 7b fine + hosted above | 39.7 / 41.5 / 43.2 | · | 82 / 90 / 100 | 0.0 / 0.0 / 0.0 | 0.4 / 0.0 / · | 7 / 25 / 0 | 3 / 13 / 0 | 0.03 / 0.16 / 0.33 | 3597 |
| B3 bottom-up + top-down, sign + 4 key terms | 44.2 / 44.9 / 49.7 | | | | | | | | |
| *vectors alone (nearest node mean)* | 84.5 / 62.8 / 68.4 | | | | | | | | |

Stability (fine nodes named again from a second sample of items):

| arm | nodes | identical sign % | same meaning (judge) % |
| --- | ---: | ---: | ---: |
| B2 bottom-up | 200 | 36.0 | 66.0 |
| B2, local 7b throughout | 200 | 48.0 | 62.0 |

- B1 top-down direct, fine level per 1,000 nodes: 1,000 calls, 3,044,321 tokens in, 114,337 out, $0.362, 1,044 call seconds.
- B2 bottom-up, fine level per 1,000 nodes: 1,000 calls, 2,292,393 tokens in, 113,039 out, $0.286, 1,046 call seconds.
- B3 bottom-up + top-down, fine level per 1,000 nodes: 1,125 calls, 2,415,841 tokens in, 166,930 out, $0.325, 1,277 call seconds.
- B3, local 7b fine + hosted above, fine level per 1,000 nodes: 1,132 calls, 1,824,754 tokens in, 106,381 out, $0.035, 3,597 call seconds.

### Wikipedia, the whole hierarchy (delivered names): 15,055 fine / 1,852 sub / 143 top nodes

Picked right = judge accuracy on the sign, % (chance 20; one standard error about 1.4). Columns fine / sub / top.

| arm | picked right, sign | picked right, long line | reads as a name | same as a sibling | holds parent words | over 24 chars | over 3 words | $ per 1,000 nodes | call seconds per 1,000 fine |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: |
| B3, local 7b fine + hosted above | · / · / · | · | 84 / 93 / 99 | 0.0 / 0.0 / 0.0 | 0.6 / 0.4 / · | 8 / 19 / 7 | 4 / 6 / 2 | 0.04 / 0.16 / 0.31 | 2554 |
| delivered (B3mix + length fix) | 36.5 / 39.6 / 51.0 | · | 81 / 91 / 99 | 0.1 / 0.0 / 0.0 | 0.7 / 0.4 / · | 2 / 6 / 6 | 2 / 2 / 2 | 0 | · |
| *vectors alone (nearest node mean)* | 86.1 / 67.3 / 71.9 | | | | | | | | |

### Cost and time

Hosted prices on 2026-11-27 (OpenRouter): Haiku 5.5 $0.10 / $0.50 per million tokens in / out; the judge $0.10 / $0.40.
A hosted call took about 1 second (10 in parallel: about 100 seconds per 1,000 fine nodes). The local 7b model named 4.1 fine
nodes a second on OpenAlex and 3.4 on Wikipedia with 8 request slots.

| fine level of a whole dataset | OpenAlex, 31,445 nodes | Wikipedia, 15,055 nodes |
| --- | ---: | ---: |
| B1 top-down direct, hosted | $7.55 | $5.45 |
| B2 bottom-up, hosted | $5.38 | $4.31 |
| B2, 8 per call, hosted | $3.50 | not run |
| B3, hosted | $7.74 | $4.89 |
| B4, hosted | $13.96 | not run |
| B3mix: local fine + hosted top-down pass (measured on the full run) | $1.07 and 2.1 GPU-hours | $0.54 and 1.2 GPU-hours |

The first five rows are the subtree's price per 1,000 nodes scaled up, not runs. What the delivered runs cost: OpenAlex $1.44 of
hosted naming (sub and top $0.28, top-down pass $1.16) plus $0.14 for the length fix, 2.3 hours of local naming and 15 minutes of
hosted calls; Wikipedia $0.87 plus $0.06, 1.2 hours and 11 minutes. Sub-containers and containers are cheap in every arm (about
$0.20 and $0.30 per 1,000, a few dollars per dataset at most); the fine level decides the bill.

Spend for the whole study: **$8.84** of the $12 cap (hosted calls were set to stop at $10): $3.81 on the OpenAlex subtree arms and
their judging, $2.02 on Wikipedia's, $1.99 and $1.01 on the two full runs. Ledger: `gsv:/data2/hunt-lab/text/naming/cost.json`.

## Findings

1. **Bottom-up then top-down (B3) is the best arm, by a little, and the top-down pass is the part that earns it.**
   - OpenAlex, sign picked right, fine / sub / top: B3 52.2 / 50.7 / 62.2; today's direct method B1 53.2 / 48.3 / 57.3; plain
     bottom-up B2 50.2 / 47.8 / 57.4; key terms 49.7 / 42.6 / 49.7; label majority 25.8 / 27.6 / 39.2.
   - Wikipedia: B3 41.3 / 41.7 / 47.5; B1 40.7 / 39.7 / 38.0; B2 36.2 / 37.4 / 41.7; key terms 41.1 / 38.1 / 39.4.
   - The top-down pass adds 2 to 5 points on OpenAlex and 4 to 6 on Wikipedia over B2, takes siblings with the same sign from
     7.2% to 0.0% (fine, OpenAlex; 8.3% to 0.0% on Wikipedia) and signs that repeat the parent's words from 3.4% to 0.2%, for
     $0.075 per 1,000 fine nodes. It renamed 68% of OpenAlex fine nodes and 78% of Wikipedia's.
   - Adding 6 titles above the fine level, or naming 8 fine nodes per call, did not move the score; 8 per call costs 65% as much
     and makes fewer sibling duplicates (2.4% against 7.2%).
   - The container numbers rest on 12 names per dataset; differences of a few points there are within what a second run would give.
2. **Three words are the limit, not the namer.** Every model arm lands between 49 and 53 at the fine level on OpenAlex (7b local,
   32b local, Haiku, one or eight nodes per call) while the vectors alone reach 83.
   - The same B3 names with four key terms in a second line: 58.4 / 57.0 / 67.2 (OpenAlex), 44.2 / 44.9 / 49.7 (Wikipedia).
     With the long line instead of the sign: 56.2 / 58.9 / 64.5.
   - Key-term signs with no model match the model's signs on this test at the fine level (49.7) because they share rare words
     with the titles, but only 49% of them read as a name (87% to 94% for model signs). "Nov Zhang", "Wang Zhang".
   - Label-majority signs read well and fail: 58% of fine siblings carry the same sign, 25.8% picked right.
3. **A local model for the fine level, the hosted one above it, is close enough and is the only arm the budget allows at full scale.**
   - B3mix against B3 on OpenAlex: 50.5 / 50.9 / 57.5 against 52.2 / 50.7 / 62.2; on Wikipedia 39.7 / 41.5 / 43.2 against
     41.3 / 41.7 / 47.5. At the fine level that is 1.7 and 1.6 points lower, under one standard error of the difference (2.0).
   - Fine-level cost $0.03 per 1,000 nodes against $0.25. The 32b model was no better than the 7b (49.3 against 49.2) and 3.5 times slower.
   - The local model alone at every level is the weakest model arm above the fine level (OpenAlex 45.9 / 48.9, Wikipedia 32.3 / 36.8).
4. **Testing a sign and repairing it (B4) did not help.** 68% of OpenAlex fine nodes lost the test on their own titles; renaming
   them moved the judged score by -0.5 / -2.5 / -3.8 and cost 80% more. Neighbouring nodes overlap, and no other three words fix that.
5. **The limits have to be enforced by code.** Asked for at most 24 characters, 13% to 22% of fine signs came back longer, and
   the top-down pass makes it worse (21% against 13%).
   - Asking again without saying how long each sign is fixed 14% of them; saying the length and retrying three times fixed 75%
     on OpenAlex (left over the limit: 4.8% of fine, 7.3% of sub, 5.0% of top signs, most of them 25 to 28 characters).
     On the whole-hierarchy panel the weak first pass scored 48.3 / 49.0 / 55.8 and the final one 48.1 / 48.2 / 55.8, so
     shortening costs under a point; it costs some readability at the fine level (74% read as a name against 79% before it).
   - The hosted model's content filter returned nothing for 5 of 2,775 direct prompts on OpenAlex and for 5 of 2,622 fine
     prompts in B2 (titles on Bacillus thuringiensis toxins, insecticides, shaped charges, atomisers); none on the Wikipedia
     subtree. The pipeline now hands those to the local model. The judge's provider blocked a few Wikipedia panel items; they count as wrong.
   - The local model without grammar-constrained JSON broke its reply for 11 of 46,500 fine nodes (named on a second try, 3 by
     the hosted model). With ollama's `format: json` every call took 2.4 seconds instead of 0.4.
6. **Wikipedia is harder, and part of the reason sits upstream of naming.** Signs are picked right 36 to 41% of the time at the fine
   level against 50 to 53 on OpenAlex, although the vectors alone do as well (84.5).
   - Many fine nodes hold passages that share a given name or a word, not a subject: "Emily Characters", "Ryan Name
     Disambiguation", "Charlie Characters".
   - No article holds a node: in the 1-in-10 passage sample the largest article of a fine node has 2% of its passages (median),
     so a sign made of article titles has nothing to stand on.
   - Names are less stable: a second sample of passages gives the same sign for 36% of fine nodes and the same meaning for 66%
     (OpenAlex: 52.5% and 81.5%).

### What I would change in the pipeline next

- Make B3mix the default: local model for the fine level, hosted for sub and top, one top-down call per sibling group, then the
  length fix and the container duplicate check in code.
- Draw key terms under the sign as a smaller second line. It is worth 5 to 6 points on OpenAlex and 3 on Wikipedia, more than any change of namer tested.
- Freeze names once published. Half the fine signs change wording when the sample changes, so a rebuilt map should keep its names
  unless a node's members change. Naming from more than 20 items, or keeping the name two samples agree on, is the untested fix.
- Give the top-down pass the icon hints too. Every record has 2 or 3, but they collide between siblings: 1,739 different nouns
  over 2,617 OpenAlex fine nodes, the ten most common on 21% of all hints (a stethoscope on 16% of the health subtree's nodes).
- Not tried: the direct prompt with neighbours on the local model (B1 was the best fine-level arm on OpenAlex and would cost
  nothing extra locally); a batching server in place of ollama (8 slots gave 1.7 times one stream).
- For Wikipedia, fix the clusters before spending more on names: cluster on title-aware or whole-article vectors, or use a denser sample.

## Not done, not checked

- Arms were compared on 12 containers per dataset, not the whole hierarchy. On OpenAlex, B2, B3 and B4 have 2,617 of 2,622 fine nodes named (the 5 refused prompts ran before the local fallback existed; none of the 5 is in the judge panel). B2 + titles, 8 per call, B4 and the 32b model ran on OpenAlex only.
- Label agreement is graded by the judge model (same subject / related / different), not by embedding similarity, and only at the
  fine level: 9 sub-containers and no container in the subtree have a topic or subfield over 50%.
- No person has read the names beyond spot checks; "reads as a name" is the judge model's opinion.
- The Wikipedia names cover the worlds track's 4,000,000-passage sample hierarchy, not all 41,969,857 passages.
- Whole-hierarchy runs: only the delivered names were judged, and only as signs. 11 fine nodes (5 OpenAlex, 6 Wikipedia) were
  named after the top-down pass and did not go through it.
- The top-down pass revises `name` and `long` only; `keywords` and `icon_hint` stay from the first naming.
- OpenAlex's full pack used 200 titles per node for key terms; Wikipedia's full pack 100 passages cut to 300 characters (the first
  attempt ran out of memory), its subtree pack 200 whole passages.
- The page was checked in headless Chromium at 1,500 px wide (plain HTML, no WebGL on it); the phone layout was not designed.
- ollama is the machine's existing service on 127.0.0.1:11434; it was left running with no model loaded.
