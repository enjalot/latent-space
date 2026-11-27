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

TABLES

## Findings

FINDINGS

## Not done, not checked

NOTDONE
