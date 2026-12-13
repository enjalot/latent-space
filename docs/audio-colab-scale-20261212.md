# Larger Audio-XL collection campaign — 12 December 2026

The user authorized scaling the successful three-CPU pilot. A supervised campaign started at **18:54:56 UTC**, with a **six-hour download budget ending around 00:55 UTC on 13 December**. The prepared plan contains 900 videos and 5,696 empty cells, partitioned into three disjoint 300-video queues.

**Actual launch:** two new Colab runtimes immediately received YouTube's “not a bot” response on the control request. They were released, without replacement. Worker 2 passed its control and is running **300 videos targeting 1,899 empty cells**. The blocked workers' unused reservations were removed. The successful pilot did not guarantee that new Colab egress IPs would work.

The first substantial checkpoint contained **42 valid previews from five attempted videos**, with no rate-limit response on the healthy worker. It was downloaded while the kernel continued working; all payload checksums and source timing bounds passed. The cloud results are staged until the active local batch releases its write lock. Live-store verification counted **850,364 remaining empty cells** before importing these cloud results, and confirmed that future local queues exclude the healthy worker's reserved videos and cells.

[Live campaign status](https://hexmap.lab.enjalot.org/hunt-lab/data/hexmap/build/audioxl365m/colab_scale_20261212/campaign_status.json) is served through the existing LAN/tailnet workshop route. It reports the latest copied checkpoint, so it can lag current downloads by a few videos.

At launch the map still lacked roughly **850,400 cell previews**. The local sampler was independently processing its current 100-video batch. Its exact pre-run queue was reconstructed from timestamped clip/attempt records: **100 videos / 1,149 cells**, matching the batch log. Those videos and cells were excluded from the cloud plan.

## Operation

- `hexmap-audio-colab-scale.service` is a named `systemd --user` service. It is a single bounded campaign, not an enabled recurring timer. No new server or tunnel was created.
- The worker retains 6–10 second pauses and stops on its first bot-check/rate-limit response. No blocked runtime is automatically replaced. Requested sections are used for late timestamps in long recordings.
- Result archives are replaced atomically after the first video, every five videos and at completion. The controller downloads and validates checkpoints while the kernel is busy. It imports under the local sampler's existing write lock; if that lock is held, the archive remains staged and import is retried.
- Successful imports preserve existing clips and rebuild shared audio assets. A durable `rebake_pending` marker ensures that a failed rebake is retried even when the subsequent import adds no new rows. The naming review's audio manifest is refreshed without changing its regenerated names.
- Future local batches exclude the cloud reservations. Reservations expire after the campaign and are removed on normal cleanup. The active local batch continues unchanged.
- Runtimes are released when their work finishes. The service has a seven-hour outer runtime limit and an `ExecStopPost` cleanup backstop. The backstop uses the Colab CLI's authenticated unassign API so a hung kernel-shutdown websocket cannot retain an allocation indefinitely.

## Status and recovery

Run directory:

`/data2/hunt-lab/hexmap/build/audioxl365m/colab_scale_20261212`

`campaign_status.json` records worker states, latest validated checkpoint summaries, imported checkpoint hashes and the deadline. Worker logs, control results, assigned targets, source snapshots and returned archives are retained beside it. `imports.log` distinguishes an intentionally deferred import from a failure. Runtime credentials/session state stay outside the served tree under `~/.local/state/hexmap-colab-audio-scale/`.

```sh
systemctl --user status hexmap-audio-colab-scale.service
journalctl --user -u hexmap-audio-colab-scale.service -n 30
cat /data2/hunt-lab/hexmap/build/audioxl365m/colab_scale_20261212/campaign_status.json
```

To stop the campaign, stop its systemd service; cleanup releases its named runtimes. Durable downloaded archives can be imported later with `import_colab_audio.py`, selecting the worker IDs that actually have result files. Do not restart the same run blindly: the controller refuses a directory that already has campaign status. Use a fresh plan for another campaign after reviewing this one's results.

The initially launched controller's source snapshot is retained. During verification, the importer gained the rebake-retry marker, and the canonical cleanup backstop gained direct runtime release after a CLI kernel shutdown stalled. The running service's cleanup command uses that canonical backstop. The two blocked runtimes were explicitly released and confirmed absent from the server assignment list.

Validation: four import/routing tests and five coverage/encoding tests pass, covering idempotent imports, content/source checks, write-lock deferral, failed-rebake recovery, long-recording routing, reservation expiry and queue selection. The active local queue reconstruction matched its logged size exactly. Cloud startup and checkpoint retrieval are verified against live runtimes; successful coverage depends on source availability and is not equated with planned cells.
