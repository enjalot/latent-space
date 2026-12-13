# Audio-XL name regeneration — 12 December 2026

The user authorized a complete naming pass with a $5 OpenRouter ceiling. The run is staged under `/data2/hunt-lab/hexmap/build/audioxl365m/naming_v3_20261212`; the old bundle and its geometry are preserved. No new embeddings or clustering are needed to improve the names.

**Completed: $0.93238018 total across 1,801 successful API requests, with no unresolved requests.** This includes both pilots, reviews and paid validation retries. [Open the new names](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-audio-names-review/#map=audioxl); [compare the previous names](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-audio-review/#map=audioxl). Both use the existing loopback-only HexMap service and workshop gateway, accessible on the owner's LAN or tailnet. No public production frontend was replaced.

| Level | Result |
| --- | ---: |
| Cells evaluated | 1,046,727 |
| Cell labels changed | 870,049 |
| Cells retaining names for insufficient caption consensus | 176,676 |
| Consensus labels identical to the previous name | 2 |
| Districts generated | 32,760 |
| Regions generated | 1,800 |
| Subfamilies generated | 221 |
| Families generated | 45 |

The shipped district confidence counts are 24,277 high, 6,243 medium and 2,240 low, including the forced low-confidence annotation for missing captions. These confidence values are model/heuristic annotations, not calibrated probabilities.

Examples: cell 6 changed from “Indoor track race · Shouts” to “Crowd voices and shouts,” and its district/region now also describe crowd voices. “Korean conversation · Preservation” became “Korean lectured speech”; “Guttural creature · Bubbling” became “Bubbling sounds.”

The new bundle is `/data2/hunt-lab/hexmap/audioxl365m-names-v3`. Large shared data remains linked to the original bundle; writable naming assets are separate. Compressed cell text shrank from 4,814,973 to 2,414,586 bytes. All 1,046,727 compressed labels were verified against the staged output, and geometry/block membership checksums match the original. All 1,800 original region names remain unchanged in the old bundle.

Six naming/budget unit tests pass. A real-bundle browser test passed the new cell-6 title, caption-basis explanation, small metadata reads, lazy timestamped source embed, audio playback, 192-bin detail waveform, mobile scrolling and cleanup, with no page errors. The provider frame was stubbed for deterministic testing. The HTTPS review page returned 200 through the existing workshop gateway. The scheduled sample-fetch timer remains active.

## Model and budget

The previous hierarchy script used `deepseek/deepseek-v4-flash`. This pass uses the pinned `deepseek/deepseek-v4.1-flash-1017` snapshot. The [OpenRouter model listing](https://openrouter.ai/deepseek/deepseek-v4.1-flash-1017) advertised $0.15/M input and $0.60/M output tokens when checked. Actual routed costs are recorded per request, rather than estimated from that listing.

`audio_name_api.py` reserves each request's conservative maximum cost before sending it. Provider prices are capped at $0.20/M input and $0.80/M output, with no per-request fee; all pilot, audit, repair and hierarchy calls share one $5 SQLite ledger. Requests with ambiguous outcomes retain their reservation. Successful responses are cached by model, prompt and settings, so resuming does not pay for completed work again. The ledger stores usage and returned names, never the API key or model reasoning.

## Method

1. Read up to ten representative captions per cell, along with predicted taxonomy and language tags. The source has 9,699,647 nonempty representative captions.
2. Generate cell labels locally from repeated audible traits, with at least two captions and 50% agreement; language and delivery modifiers require 60% support. Keep the previous label when no trait reaches consensus. Avoid taxonomy-only claims of specific activities and avoid character clipping.
3. Sample 316 cells across all 45 families, including the known crowd/sports mismatch. Generate and review 91 district names spanning every family before the full paid pass.
4. Generate district names from captions spread across each district, then summarize districts into regions, subfamilies and families. Repeated names are allowed; the model is not asked to invent distinctions for uniqueness.
5. Bake labels into a separate bundle and verify every compressed cell label against the staged text. Verify that geometry and block membership are unchanged.

The first pilot was rejected: only 201/316 labels preserved useful distinctions. The revision adds speech delivery, music and sound-source distinctions and retains existing labels for insufficient evidence. In the second pilot, 248/260 changed labels (95.4%) were judged grounded and 233/260 (89.6%) useful. Across all 316 proposals, including retained names, the reviewer preferred 230 new, 61 old and 25 ties. Of 91 district names, 84 were judged grounded and 83 useful.

These are automated reviews by the same model against text evidence, supplemented by manual inspection of flagged examples. They are not independent listening scores. Existing annotations can disagree: a language tag can conflict with a caption, and mixed gaming/effects cells can still receive broad labels such as “Speech.” Some retained names remain poor. The pilot exposes these limitations rather than treating every new label as verified truth.

There are 1,965 districts with no representative captions. Their summaries necessarily use taxonomy, language tags and existing cell labels; the bake marks these districts `taxonomy_only_v3` and low confidence regardless of the model's self-reported confidence. They are not described as caption-verified.

## Reproduce or resume

Run from the canonical checkout with the existing `fetch-env/bin/python` under the Audio-XL build directory:

```sh
python pipeline/scale/colab_audioxl365m/fetch/audio_name_evidence.py
python pipeline/scale/colab_audioxl365m/fetch/regenerate_audio_names.py pilot
# Inspect the pilot and record its acceptance before continuing.
python pipeline/scale/colab_audioxl365m/fetch/regenerate_audio_names.py hierarchy
python pipeline/scale/colab_audioxl365m/fetch/bake_audio_names.py
python pipeline/scale/colab_audioxl365m/fetch/test_audio_names.py
```

The bake refuses to overwrite an existing review bundle. Run paths and date are explicit constants for this reproducible snapshot. Pilot evidence, rejected and accepted pilot metrics, output names, cost ledger and bake verification are retained in the run directory.
