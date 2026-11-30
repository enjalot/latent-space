# Cloudflare Worker `/locate` for `baked/work_locate` on R2

Optional production accelerator for `visualizer/hexmap/search.js` when hosting the `openalex125m` hexmap bundle on Cloudflare R2.

- **Without this Worker:** `search.js` works out of the box using direct browser HTTP `Range` requests against `baked/work_locate/s0.bin..s7.bin` (zero extra server).
- **With this Worker:** A single `POST /locate` batches up to 500 OpenAlex `W...` IDs inside Cloudflare's network against the R2 bucket (`~30–60 ms`, `$0` egress, `$0.02/mo` storage for `1.4 GiB`).

## Deploy

1. Upload `baked/work_locate/` along with your `openalex125m` bundle to R2.
2. Edit `wrangler.jsonc` with your `bucket_name`, `R2_PREFIX`, and `ALLOW_ORIGIN`.
3. Deploy:
   ```sh
   npx wrangler deploy
   ```
4. Set `locateUrl: 'https://hexmap-work-locate.<your-subdomain>.workers.dev/locate'` in `visualizer/hexmap/config.js`.
