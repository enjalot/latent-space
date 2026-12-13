# Audio map review — 12 December 2026

Review: https://hexmap.lab.enjalot.org/hunt-lab/hexmap-audio-review/#map=audioxl

This is a separate viewer copy on the existing `hexmap-web.service` (GSV, 127.0.0.1:5240). The existing `hexmap` workshop route has LAN and tailnet access, expires 2027-01-07 11:07 UTC, and requires GSV to remain awake. No new listener or tunnel was started. Changes are in `visualizer/hexmap/` and `pipeline/scale/colab_audioxl365m/fetch/`. Production frontend publishing is not part of this pass. Local preview metadata and the scheduled sampler have been updated.

## What changed

- Map waveforms display 8, 16, then 32 bins at 44, 80, and 140 px cell widths. Maximum amplitude within each group preserves short transients that the old six-point subsampling missed. Marks grow to 46 px high. The existing 32-byte RMS envelope and centroid byte are unchanged; no additional waveform transfer or rebake is needed.
- Details show a 192-peak waveform after decoding a preview, computed once from the PCM already in memory. A WeakMap lets it expire with the decoded buffer. Before playback the compact stored envelope is shown. The map continues using compact envelopes.
- Source recording, local browsing preview, and cell/group evidence are distinct. Every audio record has an Inspect recording action. A neighboring preview is explicitly identified; it is not presented as evidence for the selected cell.
- Provider players load on request. YouTube starts at the recorded source segment start and can continue into the surrounding video. The link remains available when a provider disables embedding or removes a video. Source replacement, preview playback, and drawer closure remove the old external player. Stopping a preview now also invalidates pending asynchronous playback.
- Source clip start/end and length appear beneath the player. The segment bar marks the stored preview only when its extraction offset is known. Total video duration is not assumed. Old previews state that their exact extraction offset was not recorded. New YouTube extractions retain the chosen window offset and respect source segment ends, including clips shorter than three seconds.
- Hover plays two seconds; the stored preview is usually three seconds. The UI no longer calls everything an open-licensed three-second recording. It displays per-record license metadata without treating source availability as license evidence.
- Audio source/preview and records share one scroll container, so the player cannot push all the records off a short mobile viewport.
- Text and audio labels stay at 13 CSS px. More of the same prefix is revealed as room grows; overflow is ellipsized. Removed the longest-keyword/full-label swap and history-dependent font-size interpolation. Panning does not relayout labels.

## Data and transfer budget

At the latest completed scheduled batch: **195,989 / 1,046,727 cells (18.72%)** have a stored preview; 31,228 / 32,760 districts have at least one and 21,369 have at least six. Waveforms occupy 6.38 MiB gzipped; audio is approximately 1,410.6 MiB in 23 spatial shards.

Previously, opening a detail pane fetched the entire preview metadata map. With timing fields that file is 9,138,866 bytes. `meta_tile_pattern` now partitions metadata on the same 16×16 coordinate grid as the audio. The tested cell fetched **1,426 bytes** of gzip metadata, with no bulk metadata request. The viewer retains at most 24 metadata tiles. The legacy bulk map remains for old viewers/bundles. Tiles add about 39 MiB of filesystem allocation (many small files); this exchanges modest storage for substantially smaller detail requests.

## Source survey

Counts below are from local `meta/src_id.u8.npy` and `meta/vocabs.json` across the 364,959,166 mapped rows. Source dataset names are not necessarily hosting providers.

| Dataset/source label | Mapped rows | Playback implication |
| --- | ---: | --- |
| YouTube (bulk) | 315,559,227 | YouTube player, timestamped source |
| BVD (bulk) | 18,104,681 | All 245,286 BVD candidates in the local queue have YouTube URLs/IDs; the label is not a separate provider |
| Common Crawl (bulk) | 13,540,420 | Many unrelated hosts; direct media or external page, not one embeddable service |
| Unknown/empty source | 4,098,228 | Must inspect the record's URL rather than guess |
| CommonVoice_22_0 | 3,889,408 | Dataset/archive distribution; no stable per-record embed inferred |
| Audioset | 1,026,618 | YouTube-backed records can use the same adapter |
| audsemthinker | 945,388 | Dataset label; URL determines available playback |
| Jamendo | 927,183 | Track widget or direct audio |
| emolia-balanced-5M | 922,105 | Dataset/archive source |

All **10,399,531 representative metadata rows** were surveyed: **9,732,681 (93.59%)** have YouTube IDs. Among remaining URLs the largest hosts were Apple audio previews (111,757 on audio-ssl.itunes.apple.com), Mozilla Data Collective (110,300), Hugging Face (77,897), and Jamendo track pages (31,278). Other substantial sources include IBS audio excerpts, game-sound servers, nugs.net clips, Zenodo, DOI pages, OpenSLR, Kaggle, GitHub, Freesound (5,533), and xeno-canto (4,024). These are representative-row counts, not full-corpus proportions or unique recordings.

The stored preview collection is different: 97,286 preview URLs point to Hugging Face, 32,623 to YouTube, 1,759 to Jamendo storage, 1,232 to archive.org, and 1,181 to Apple's audio-ssl host. Some Hugging Face links identify a dataset or TAR shard rather than a single recording; they must not become fake audio players.

| Provider / URL type | Embed status in this pass | Timing |
| --- | --- | --- |
| YouTube, youtu.be | Supported via youtube-nocookie iframe | `start` in seconds; source bounds below player. Embedding permission remains per video. [Official parameters](https://developers.google.com/youtube/player_parameters) |
| Freesound sound page | Supported iframe; direct preview files use native audio | No start-time promise for the widget. [Freesound's embed explanation](https://freesound.org/forum/freesound-project/43840/) |
| Internet Archive item page | Supported item iframe; direct file URLs use native media | Item widget does not imply a specific file/offset. [Embedding guide](https://aset.az.gov/sites/default/files/media/HowToEmbedArchiveAudio.pdf) |
| SoundCloud track | Supported widget | Start-time seeking is possible through its API but is not implemented here. [Widget API](https://developers.soundcloud.com/docs/api/html5-widget) |
| Jamendo track / storage trackid | Supported track widget | Tested the official `widgets.jamendo.com/v3/track/1132680?autoplay=0` endpoint (200 with track metadata); no widget timestamp promise |
| Apple, game sounds, other direct mp3/ogg/wav/m4a/flac/mp4/webm; Spotify mp3-preview URLs | Native audio/video on request | Seek when a source start is known and the server/browser supports it. These can already be excerpts, not full originals. |
| HF TAR/dataset, Mozilla, OpenSLR, Zenodo, Kaggle, GitHub, DOI pages | Source link; local stored preview still plays | No individual recording locator is inferred from an archive/homepage |
| xeno-canto | External link in this pass | An embed workflow exists, but its current endpoint was not verified here; no guessed adapter |

The [dataset card](https://huggingface.co/datasets/laion/laion-audio-xl) distinguishes machine-generated captions, predicted taxonomy/language, hosted audio, and link-only records. Provider adapters are deliberately based on recognized URLs, not the dataset label.

## Naming findings

Update: the user subsequently authorized a $5 naming run. See [the regeneration report](audio-name-regeneration-20261212.md) for the revised method, pilot results, costs and review bundle. The findings below describe the names before that run.

`upgrade_audio_names.py` constructs cell names from the most common taxonomy leaf among up to ten medoids, a dominant language, and a caption phrase distinctive relative to the district. It clips the resulting name to approximately 32–34 characters. District/region/family summaries use the stored evidence and generated names. The currently fetched sample may not be the naming medoid, and a fallback sample may be in another cell entirely.

A concrete example is cell 6, labeled **Indoor track race · Shouts**, in **Italian Football Shouts / Indoor Track Snowball**. The stored preview caption says a man shouts “Hey!” while others talk. Among its 225 records, the most common classes include indoor track race finish (57), snowball throwing (53), and outdoor social gathering ambience (18). “Crowd voices and shouts” would describe the shared audible feature more conservatively than a specific sport, but that proposed rename has not been baked. Other rows mix animal-class predictions with crowd/sport captions, demonstrating that the underlying annotations are not clean ground truth.

The drawer now exposes the naming basis and frequent classes so these disagreements can be investigated by listening. This pass does **not** regenerate a million names from one selected preview. A future naming bake should prioritize observable acoustic properties shared across several representative recordings, use a specific activity only when the evidence agrees, retain confidence/evidence, and avoid hard character clipping when the frontend can wrap/truncate naturally. Low-confidence or mixed cells should receive broader names. This is a dataset-quality task as well as a typography task.

## Sampler

The existing timer was already enabled and healthy: 100 videos every six hours with 6–10 second pauses and existing rate-limit/bot circuit breakers. The 12:13–13:31 UTC run attempted 100 videos, succeeded on 60, and added 299 cells. Its old `quilt_shared` queue stopped contributing to a district after six samples and excluded any repeated video within that district.

The new `coverage` queue:

- reads the full YouTube candidate table, not just the precomputed K=6 quilt;
- excludes cells already filled and known permanently unavailable videos;
- can choose an alternate candidate after a dead video;
- prioritizes empty districts, then useful cells per video;
- prefers new videos within a district without making diversity a hard ceiling on per-cell coverage;
- caps each video at 12 candidate sections and keeps all existing network pacing/download caps;
- skips audio rebaking when a batch adds no previews.

The final dry run selects **1,187 empty cells across 100 videos**, maximum 12 per video. This is potential coverage, not a success-rate forecast. The three-video live validation completed; all three sources were unavailable (32 candidate cells), correctly recorded for future exclusion. It added no clips. The next scheduled run is **2026-12-12 18:13:05 UTC**.

Active service override: `~/.config/systemd/user/audioxl-yt-drip.service.d/coverage.conf`, pointing to the canonical `latent-hunt-lab` checkout rather than the older text2d worktree. Timer interval, 100-video budget, and 6–10s pacing are unchanged. The transient validation service finished. To return to the old queue while keeping current code, set `FETCH_MODE=quilt_shared` in the override and reload systemd; to restore the former worktree service, remove only that override and reload.

Still missing: 850,738 cell previews. At roughly 1,200 added cells/day, filling every gap would take about 709 days even if every cell had a usable source. Expanding the hosted/direct-media candidate passes and measuring yield per source is a better next step than increasing YouTube request rate. The queue now has room to grow, but full coverage is not claimed.

## Validation

- Existing 14 JavaScript unit checks pass. A real OpenAlex view also confirms 13 px text labels and a functioning text-only drawer.
- Audio URL/timing/provider isolation and peak aggregation checks pass.
- Three coverage queue tests cover filled-cell exclusion, dead-video alternates, the per-video cap, empty-district priority, and diversity without a coverage ceiling.
- Synthetic audio encoding checks preserve a known selected offset, reject an out-of-range seek instead of falsely reporting the requested time, and bound decoding to a short segment.
- Real Audio-XL integration test: one small metadata tile, no eager provider request, timestamped embed construction, source switching, preview playback, 192-bin detail waveform, 390 px mobile layout/scrolling, and playback/frame cleanup. Provider content is stubbed for this deterministic test; third-party availability is not claimed for every recording.
- Existing gesture harness passes in dark and light modes at DPR 2: pinch/wheel anchoring, no release/settle visual changes, and 0 px audio-label font-size change through a slow pinch.
- Verified HTTPS review page through the existing workshop gateway and verified the existing source listener is bound to 127.0.0.1.
