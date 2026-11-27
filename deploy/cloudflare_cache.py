#!/usr/bin/env python3
"""Cloudflare cache rule for the hunt release on assets.latent.download: cache everything under /hunt/ and respect the
objects' own Cache-Control (they are immutable). Without it Cloudflare caches only its default extensions, so .blob,
.json, .ktx2, .idx and .txt would go to R2 on every request. Same shape as latent-craft's /monet/ rule
(ops/cloudflare_setup.py, whose API helpers this uses); existing rules are neither changed nor reordered.

  python3 deploy/cloudflare_cache.py            # show the zone's cache rules
  python3 deploy/cloudflare_cache.py --apply    # add the rule if it is not there
Token: CLOUDFLARE_TOKEN / CLOUDFLARE_ACCOUNT in ~/code/.env (never printed)."""
import json, sys
from pathlib import Path
from urllib.parse import urlencode
sys.path.insert(0, str(Path.home() / 'code/latent-craft/ops'))
from cloudflare_setup import api, read_credentials, require  # noqa: E402

DOMAIN = 'assets.latent.download'
RULE = {'ref': 'latent_hunt_static_assets', 'description': 'Cache immutable latent-hunt-lab release assets',
        'expression': f'(http.host eq "{DOMAIN}" and starts_with(http.request.uri.path, "/hunt/"))',
        'action': 'set_cache_settings', 'action_parameters': {'cache': True, 'edge_ttl': {'mode': 'respect_origin'}, 'browser_ttl': {'mode': 'respect_origin'}}, 'enabled': True}

cred = read_credentials(Path.home() / 'code/.env')
zones = require(api(cred, '/zones?' + urlencode({'account.id': cred['CLOUDFLARE_ACCOUNT'], 'per_page': 50})), 'List zones')
zone = [z for z in zones if DOMAIN.endswith('.' + z['name']) and z['status'] == 'active']; assert len(zone) == 1, [z['name'] for z in zones]
endpoint = f"/zones/{zone[0]['id']}/rulesets/phases/http_request_cache_settings/entrypoint"
show = lambda e: print(json.dumps([{k: r.get(k) for k in ('ref', 'expression', 'action_parameters', 'enabled')} for r in e.get('rules', [])], indent=1))
entry = require(api(cred, endpoint), 'Read cache rules'); show(entry)
owned = next((r for r in entry.get('rules', []) if r.get('ref') == RULE['ref']), None)
if owned is not None:
    sys.exit('rule changed since it was added; review before replacing' if any(owned.get(k) != v for k, v in RULE.items()) else 0)
if '--apply' not in sys.argv: sys.exit('rule not present; --apply adds it')
require(api(cred, f"/zones/{zone[0]['id']}/rulesets/{entry['id']}/rules", 'POST', RULE), 'Add hunt cache rule')
print('added:'); show(require(api(cred, endpoint), 'Read cache rules'))
