# deploy: public static site + R2 data

The prototype is a static page (no build step) that reads a lot of data by HTTP range. Publicly, the page goes on
GitHub Pages and the data on Cloudflare R2 (bucket `latent-craft`, `https://assets.latent.download/`, shared with
latent-craft, whose `docs/r2-operations.md` covers the bucket, tokens and cache rules).

| step | command | touches |
| --- | --- | --- |
| 1. what will be sent, what it costs | `uv run --with boto3 deploy/r2.py plan [--worlds …]` | nothing |
| 2. send the data | `uv run --with boto3 deploy/r2.py upload --publish` | R2 (resumable, never overwrites) |
| 3. check the bucket from outside | `uv run --with boto3 deploy/r2.py check` | reads public URLs |
| 4. build the site | `RELEASE=20261127a deploy/build-pages.sh` | `gsv:/data2/hunt-lab/pages-dist` |
| 5. check the site in a browser | `node deploy/check-site.mjs --live` (without `--live`: R2 answered from the LAN copy) | nothing |
| 6. publish the site | `deploy/publish-pages.sh --push` | `gh-pages` branch |

`export UV_CACHE_DIR=/data/cache/uv` first. Run long uploads under `systemd-run --user`.

- **Where the page looks:** `visualizer/world3d/config.js` (`DATA`, `MONET_THUMBS`, `SEARCH`). The LAN values are in the
  repo; `build-pages.sh` writes the public ones into the build. Search needs the SigLIP 2 service on gsv, so the public
  build hides it.
- **Keys:** `hunt/<release>/` mirrors `/hunt-lab/data/` (`cluster/<world>/…`, `cluster/proto-aux/…`). MONET thumbnails are the
  128 px store already in the bucket (`monet/thumbs/full-128-20260908a/shards/`); a MONET world sends `refs128/`
  (`deploy/refs128.py <world>`) instead of `refs/`. Objects are immutable (`max-age=31536000, immutable`): a rebuilt world
  means a new release name, and the old prefix can be deleted when no published site reads it.
- **Cloudflare cache rule:** `deploy/cloudflare_cache.py` shows the zone's cache rules and (`--apply`) adds
  `latent_hunt_static_assets`, which caches everything under `/hunt/` and respects the objects' Cache-Control. Added
  2026-11-27, next to latent-craft's `/monet/` rule.
- **Objects over 512 MB** (only the local-surgery world's own thumbnail blobs) need an exact-path cache bypass or
  re-sharding before that world is published; `r2.py plan` lists them.
