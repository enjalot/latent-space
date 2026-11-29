"""Fake per-picture records for the viewer's synthetic bundle, so the information panel can be built before the
pipeline bakes the real ones (CONTRACT-CHANGES.md will be final). Layout assumed here (as proto/cluster/build_info.py,
but per picture in members.bin order): baked/info/info.txt one JSON object per picture back to back; info.idx u64 n+1
byte offsets; manifest.info = {fields: {key: {label, link}}, collections: {key: {description, home, licence, credit}}}.
    python3 proto/hexmap/tools/fake_info.py /data2/hunt-lab/hexmap/viewer-synth
"""
import json, os, struct, sys, random
D = sys.argv[1]; n = os.path.getsize(f'{D}/members.bin') // 8; os.makedirs(f'{D}/baked/info', exist_ok=True)
random.seed(1); off = [0]; out = open(f'{D}/baked/info/info.txt', 'wb')
for i in range(n):
    r = {'s': random.choice(['laion', 'cc12m', 'wikimedia']), 'u': f'https://example.org/image/{i}.jpg', 'w': 640 + i % 500, 'h': 480 + i % 300}
    if i % 7 == 0: r['t'] = 'A deliberately long title for picture %d, so that the panel has to wrap or truncate this text and show it in full on tap.' % i
    b = json.dumps(r, separators=(',', ':')).encode(); out.write(b); off.append(off[-1] + len(b))
out.close(); open(f'{D}/baked/info/info.idx', 'wb').write(struct.pack(f'<{len(off)}Q', *off))
m = json.load(open(f'{D}/manifest.json'))
m['info'] = {'version': 'viewer-fake', 'record': 'baked/info/info.txt', 'index': 'baked/info/info.idx',
  'fields': {'t': {'label': 'Title'}, 's': {'label': 'Source collection'}, 'u': {'label': 'Original', 'link': True}, 'w': {'label': 'Width', 'unit': 'px'}, 'h': {'label': 'Height', 'unit': 'px'}},
  'collections': {c['key']: {'description': f'Test collection {c["name"]}.', 'home': 'https://example.org/', 'licence': 'CC BY 4.0', 'credit': 'Example credit line.', 'commercial_ok': c['id'] != 2} for c in m['collections']}}
json.dump(m, open(f'{D}/manifest.json', 'w'), indent=1)
for g in ('manifest.json.gz',):
    if os.path.exists(f'{D}/{g}'): os.remove(f'{D}/{g}')
print('ok', n)
