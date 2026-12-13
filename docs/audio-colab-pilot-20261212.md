# Audio sampling on three Colab CPU workers — 12 December 2026

The experiment worked: **194 new previews were imported and baked**, increasing coverage from 195,989 to **196,183 / 1,046,727 cells (18.74%)**. Thirty-six previously silent districts now have a preview. All three runtimes were shut down after the bounded experiment; the existing local six-hour timer remains active.

[Browse the updated audio map](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-audio-names-review/#map=audioxl).

## Measured results

Each standard CPU runtime had two CPUs and a distinct outbound IP, recorded only as a hash. All three first downloaded the same three-second control successfully. The control video had also been downloaded by the home sampler earlier that day. The workers used the same yt-dlp version as the local sampler, `2026.11.23`, with its default JavaScript dependencies and a supported Node runtime. See yt-dlp's [runtime setup documentation](https://github.com/yt-dlp/yt-dlp/wiki/EJS).

| Worker | Videos attempted | Videos yielding previews | New cells | Download/encode time |
| --- | ---: | ---: | ---: | ---: |
| CPU 1 | 10 | 10 | 78 | 403 seconds |
| CPU 2 | 10 | 6 | 56 | 347 seconds |
| CPU 3 | 10 | 7 | 53 | 238 seconds |
| Timestamp-only recovery on CPU 3 | 1 already-tested video | 1 | 7 | 82 seconds |

The three-worker main pass yielded **187 clips in about 6.7 minutes**, excluding runtime setup, input preparation, transfer back and the local bake. There were **no bot-check or rate-limit stops**. Seven source videos failed; among individual cells, the main pass had 61 decode failures, 40 other yt-dlp failures, 22 unavailable and 12 private responses. Those are cell counts, not distinct-video counts.

The latest local batch had produced 299 clips in 77.2 minutes. That is a useful operational reference, but this is not a controlled speedup estimate: the new coverage queue selects different videos and more cells per video. The result demonstrates that three cloud CPU workers can fetch useful samples concurrently; it does not establish a sustainable higher request rate or guarantee that future Colab IPs will work.

Colab reported a combined rate of **0.24 compute units/hour** while all three runtimes were assigned. The displayed balance changed from 494.24 to 494.22 units; this display is rounded and may lag billing. Final status: zero assignments and zero current usage rate. The OpenRouter naming budget was not used.

## Transfer and the long-video fix

The main pass downloaded about **3.54 GB inside Colab**. Many high-yield candidate videos are six to eleven hours long. The old `len(rows) >= 6` rule selected a full audio stream even for widely separated timestamps. The 160 MiB cap left late sections undecodable in some of these recordings.

For a concrete recovery test, CPU 3 requested seven missed timestamps from one such video. It recovered all seven using **664,991 bytes** in 82 seconds. The earlier shared-stream attempt had downloaded about 164 MB and recovered only three of that video's ten target cells. Section extraction was slower per request in this example, but substantially cheaper in transfer and successful at the late timestamps.

The canonical sampler now uses `--download-mode auto`: timestamps beyond the first 30 minutes use requested sections; shared-stream reuse remains available for at least six early samples. Explicit `shared` and `sections` modes allow future comparisons. The Colab worker uses this same decision. The next local timer run picks up this change automatically.

Only **1,350,407 bytes of final Opus previews**, plus waveforms, metadata and archive overhead, came back to GSV. Raw source downloads were removed in the workers. The local bake completed in 8.4 seconds and refreshed the naming review's audio metadata while preserving its names.

## Work partitioning and integration

- Three disjoint queues contained 30 videos and 322 initially empty cells. The first 100 videos in the local coverage queue were left for the next local batch.
- Each worker retained the existing 6–10 second jittered pauses, bounded its run to ten videos and twelve sections per video, and stopped on its first bot-check/rate-limit response. A 15-minute deadline stops new videos. No account cookies, proxy rotation or replacement runtimes were used.
- Workers returned separate archives. They never wrote the shared database or live audio assets.
- The local importer verified assigned cell/row/video IDs, Ogg payload checksums, 32-bin waveforms, durations and extraction offsets before writing. It used the local sampler's `yt_drip.lock`, preserved existing clips, and retained attempted-source outcomes. Cloud-region restrictions are not recorded as globally permanent failures.
- Importing the same archive twice skips existing clips and duplicate attempt records. The importer can rerun the bake after an interrupted import.

## Code and artifacts

Under `pipeline/scale/colab_audioxl365m/fetch/`:

- `prepare_colab_audio.py` exports small disjoint jobs from the live coverage queue without changing the store.
- `colab_youtube_probe.py` performs one bounded control download on a CPU runtime.
- `colab_audio_worker.py` reuses the canonical fetcher and encoder and returns an isolated result archive.
- `import_colab_audio.py` validates, merges and optionally rebakes the results under the shared lock.
- `test_colab_audio.py` checks long-video routing, corrupt/mismatched input rejection, timing bounds and idempotent imports.

Run artifacts are in `/data2/hunt-lab/hexmap/build/audioxl365m/colab_pilot_20261212`, including assigned queues, input/result archives, control reports, import reports and `experiment_summary.json`. Colab session state lives outside the served tree at `~/.local/state/hexmap-colab-audio/sessions.json`, using the existing ADC authentication. Create its parent directory before invoking the CLI with `--config`.

For another bounded run, use a fresh output directory with `prepare_colab_audio.py`, create three named CPU sessions with `colab --auth adc new`, run the control, upload each worker's archive to `/content/input.tar.gz`, and execute `colab_audio_worker.py` with `--env HEXMAP_WORKER_ID=N`. Download `/content/result.tar.gz` before stopping each session. Then run the importer against the run directory with `--rebake` and, if applicable, `--review-bundle /data2/hunt-lab/hexmap/audioxl365m-names-v3`. The [Colab operator skill](/home/enjalot/.local/share/uv/tools/google-colab-cli/lib/python3.13/site-packages/colab_cli/SKILL.md) documents the CLI lifecycle; `colab skill` also prints it.

Three importer/routing tests and four coverage tests passed. Live browser playback passed for a newly added cell from each worker and a recovered late-timestamp cell (544222, 36445, 988306 and 379269): correct source offsets, successful playback, 192-bin detail waveforms and no page errors. The viewer reports 196,183 packed cells. Details are retained in `browser_verification.json` in the run directory.
