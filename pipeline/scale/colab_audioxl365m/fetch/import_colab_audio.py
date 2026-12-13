"""Validate and merge an isolated Colab pilot, preserving existing clips.

Uses the same lock as the local timer. Re-importing a downloaded result is safe.
"""
import argparse
import fcntl
import gzip
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tarfile


def read_result(archive, targets):
    planned = {int(r['cell']): r for r in targets}
    with tarfile.open(archive) as t:
        members = t.getmembers()
        if any(not m.isfile() or Path(m.name).name != m.name or m.size > (25_000_000 if m.name == 'result.json' else 5_000_000) for m in members):
            raise ValueError('Unexpected result archive member')
        if len({m.name for m in members}) != len(members):
            raise ValueError('Duplicate archive members')
        result = json.load(t.extractfile('result.json'))
        clips = []
        seen = set()
        for c in result['clips']:
            cid = int(c['cell_id'])
            r = planned[cid]
            if cid in seen or c['row_id'] != r['row'] or c['youtube_id'] != r['youtube_id']:
                raise ValueError('Clip does not match its assigned source')
            seen.add(cid)
            if c['file'] != f'{cid}.opus':
                raise ValueError('Unexpected clip filename')
            opus = t.extractfile(c['file']).read()
            if len(opus) != c['bytes'] or hashlib.sha256(opus).hexdigest() != c['sha256'] or not opus.startswith(b'OggS'):
                raise ValueError('Corrupt audio payload')
            wf = bytes.fromhex(c['wf_hex'])
            if len(wf) != 32 or not 0 <= c['sc_u8'] <= 255 or not 0 < c['duration_s'] <= 3.01:
                raise ValueError('Invalid waveform or duration')
            offset = c['preview_start_s']
            start = float(r['start_s'] or 0)
            if not math.isfinite(offset) or offset < start-0.01 or offset > start+8:
                raise ValueError('Preview offset is outside the requested window')
            if r['end_s'] and r['end_s'] > start and offset+c['duration_s'] > r['end_s']+0.1:
                raise ValueError('Preview extends beyond the source segment')
            clips.append((c, opus, wf, r))
        for a in result['attempts']:
            r = planned[int(a['cell_id'])]
            if a['url'] != 'https://www.youtube.com/watch?v='+r['youtube_id']:
                raise ValueError('Attempt does not match its assigned source')
        return result, clips


def main():
    p = argparse.ArgumentParser()
    p.add_argument('run_dir', type=Path)
    p.add_argument('--workers', type=int, nargs='+', default=[1, 2, 3], help='Worker IDs to import')
    p.add_argument('--rebake', action='store_true')
    p.add_argument('--review-bundle', type=Path)
    p.add_argument('--incremental', action='store_true', help='Rebake only when this import adds clips')
    p.add_argument('--rebake-script', type=Path, default=Path(__file__).with_name('merge_and_rebake.py'))
    a = p.parse_args()
    from store import FETCH_ROOT, BUNDLE_ROOT, QuiltStore
    prepared = []
    for w in a.workers:
        targets = json.loads((a.run_dir/f'worker-{w}-targets.json').read_text())
        prepared.append(read_result(a.run_dir/f'worker-{w}-result.tar.gz', targets))
    with (FETCH_ROOT/'yt_drip.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('IMPORT_DEFERRED: local sampler holds the write lock', flush=True)
            raise SystemExit(75)
        store = QuiltStore(shard_base=3000)
        added, skipped, attempts_added = 0, 0, 0
        tier = 'S5_colab_'+a.run_dir.name
        try:
            for result, clips in prepared:
                for c, opus, wf, r in clips:
                    saved = store.save_clip(cell_id=c['cell_id'], row_id=c['row_id'], tier=tier,
                        audio_id=None, source=r['source'], licence=r['licence'], caption=r['caption'],
                        tax_l1=r['tax_l1'], opus=opus, wf=wf, sc_u8=c['sc_u8'],
                        duration_s=c['duration_s'], preview_start_s=c['preview_start_s'])
                    added += int(saved)
                    skipped += int(not saved)
                for rec in result['attempts']:
                    rec = dict(rec)
                    # A cloud-region restriction is not evidence that the home sampler cannot fetch it.
                    if rec['status'] in ('geo_blocked', 'copyright'):
                        rec['status'] = 'remote_'+rec['status']
                    exists = store.conn.execute('SELECT 1 FROM attempts WHERE tier=? AND cell_id=? AND url=? AND status=? LIMIT 1',
                        (tier, rec['cell_id'], rec['url'], rec['status'])).fetchone()
                    if not exists:
                        store.record_attempt(tier=tier, host='www.youtube.com', **rec)
                        attempts_added += 1
        finally:
            store.close()
        report = dict(added=added, skipped_existing=skipped, attempts_added=attempts_added,
                      workers=[r['report'] for r, _ in prepared])
        (a.run_dir/'import_report.json').write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)
        pending = a.run_dir/'rebake_pending'
        if added:
            pending.touch()
        if a.rebake and (added or pending.exists() or not a.incremental):
            # Rebuilding also recovers a prior import that completed before an interrupted bake.
            subprocess.run([sys.executable, str(a.rebake_script)], check=True)
            if a.review_bundle:
                # The naming review shares the audio assets, but has a separate naming manifest.
                dest = a.review_bundle/'manifest.json'
                source = json.loads((BUNDLE_ROOT/'manifest.json').read_text())
                review = json.loads(dest.read_text())
                if (a.review_bundle/'baked/opus').resolve() != (BUNDLE_ROOT/'baked/opus').resolve():
                    raise ValueError('Review bundle does not share these audio assets')
                review['baked']['audio_opus'] = source['baked']['audio_opus']
                payload = json.dumps(review, indent=1).encode()
                dest.write_bytes(payload)
                dest.with_suffix('.json.gz').write_bytes(gzip.compress(payload, 9))
            pending.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
