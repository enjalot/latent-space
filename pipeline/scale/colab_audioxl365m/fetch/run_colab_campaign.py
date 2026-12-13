"""Supervised, bounded three-CPU campaign with durable checkpoints and serial imports.

Run under systemd --user. No listeners, GPU allocation, or automatic replacement
of blocked workers. CLI authentication/session state stays outside the served tree.
"""
import argparse
import concurrent.futures
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tarfile
import threading
import time

HERE = Path(__file__).resolve().parent
CLI = str(Path.home()/'.local/bin/colab')
STATE_ROOT = Path.home()/'.local/state/hexmap-colab-audio-scale'
STATE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
CONFIG = str(STATE_ROOT/'sessions.json')
PREFIX = 'hex-audio-scale-'


def cli(*args):
    return [CLI, '--auth', 'adc', '--config', CONFIG, *map(str, args)]


def release_command(w):
    return [str(Path(CLI).resolve().with_name('python')), str(HERE/'release_colab_worker.py'), CONFIG, PREFIX+str(w)]


def atomic_json(path, value):
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value, indent=2))
    temp.replace(path)


def stop_workers():
    """Also suitable for systemd ExecStopPost after an interrupted controller."""
    for w in range(1, 4):
        try:
            r = subprocess.run(release_command(w), capture_output=True, text=True, timeout=150)
            print(f'Cleanup worker {w}: rc={r.returncode}', flush=True)
        except subprocess.TimeoutExpired:
            print(f'Cleanup worker {w}: CLI timeout; cleanup must be retried', flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('run_dir', type=Path, nargs='?')
    p.add_argument('--hours', type=float, default=6)
    p.add_argument('--cleanup', action='store_true')
    a = p.parse_args()
    if a.cleanup:
        stop_workers(); return
    if a.run_dir is None or not 0 < a.hours <= 6:
        p.error('A prepared run directory and at most six hours are required')
    from store import FETCH_ROOT
    root = a.run_dir.resolve()
    plan = json.loads((root/'plan.json').read_text())
    if len(plan['workers']) != 3 or any(w['videos'] > 300 for w in plan['workers']):
        raise ValueError('Expected a prepared three-worker plan, at most 300 videos each')
    if (root/'campaign_status.json').exists():
        raise RuntimeError('Existing campaign status found; inspect checkpoints before starting a new campaign')
    lock = (STATE_ROOT/'campaign.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    claim_path = FETCH_ROOT/'colab_claims.json'
    if claim_path.exists():
        old = json.loads(claim_path.read_text())
        if old['expires_at'] > time.time():
            raise RuntimeError('Another campaign still owns active queue reservations')
    cells, videos = set(), set()
    for w in plan['workers']:
        rows = json.loads((root/f'worker-{w["worker"]}-targets.json').read_text())
        cs, vs = {r['cell'] for r in rows}, {r['youtube_id'] for r in rows}
        if cells & cs or videos & vs:
            raise ValueError('Worker queues overlap')
        cells.update(cs); videos.update(vs)
    started = time.time()
    deadline = started+a.hours*3600
    claims = dict(run=str(root), expires_at=deadline+1800, cells=sorted(cells), videos=sorted(videos))
    atomic_json(claim_path, claims)
    stop = threading.Event()
    guard = threading.Lock()
    statuses = {str(w): dict(state='starting') for w in range(1, 4)}
    imported = {}
    status = dict(started_at=started, deadline=deadline, phase='running', plan_cells=len(cells),
                  plan_videos=len(videos), workers=statuses, imported_checkpoints=imported)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    def save_status():
        with guard:
            status['updated_at'] = time.time()
            atomic_json(root/'campaign_status.json', status)

    def command(w, label, argv, timeout):
        with (root/f'worker-{w}-{label}.log').open('a') as out:
            result = subprocess.run(argv, stdout=out, stderr=subprocess.STDOUT, timeout=timeout)
        if result.returncode:
            raise RuntimeError(f'{label}: command exit {result.returncode}; see worker log')

    def worker(w):
        name = PREFIX+str(w)
        try:
            command(w, 'create', cli('new', '-s', name), 180)
            if stop.is_set():
                return
            command(w, 'probe', cli('exec', '-s', name, '-f', root/'colab_youtube_probe.py', '--timeout', '240'), 300)
            command(w, 'control', cli('download', '-s', name, '/content/hexmap-audio-probe/report.json', root/f'worker-{w}-control.json'), 90)
            probe = json.loads((root/f'worker-{w}-control.json').read_text())
            if not probe.get('success') or probe.get('blocked'):
                raise RuntimeError('Control failed; this worker will not be replaced')
            if stop.is_set():
                return
            command(w, 'upload', cli('upload', '-s', name, root/f'worker-{w}-input.tar.gz', '/content/input.tar.gz'), 90)
            remaining = max(60, int(deadline-time.time()))
            with guard:
                statuses[str(w)].update(state='running', egress_hash=probe['egress_hash'])
            save_status()
            command(w, 'download', cli('exec', '-s', name, '-f', root/'colab_audio_worker.py',
                '--env', f'HEXMAP_WORKER_ID={w}', '--env', 'HEXMAP_MAX_VIDEOS=300',
                '--env', f'HEXMAP_MAX_SECONDS={remaining}', '--env', 'HEXMAP_DOWNLOAD_MODE=auto',
                '--timeout', '600'), remaining+600)
            with guard:
                statuses[str(w)]['state'] = 'finished'
        except Exception as e:
            with guard:
                statuses[str(w)].update(state='failed', error=str(e))
            print(f'Worker {w}: {e}', flush=True)
        finally:
            # Main loop retrieves the final checkpoint before releasing the VM.
            save_status()

    def retrieve(w):
        name = PREFIX+str(w)
        temp = root/f'worker-{w}-download.tmp'
        try:
            with (root/f'worker-{w}-checkpoints.log').open('a') as log:
                r = subprocess.run(cli('download', '-s', name, '/content/result.tar.gz', temp),
                                   stdout=log, stderr=subprocess.STDOUT, timeout=90)
            if r.returncode:
                return False
            # Validate a complete archive before replacing the last durable checkpoint.
            from import_colab_audio import read_result
            report, _ = read_result(temp, json.loads((root/f'worker-{w}-targets.json').read_text()))
            target = root/f'worker-{w}-result.tar.gz'
            digest = hashlib.sha256(temp.read_bytes()).hexdigest()
            temp.replace(target)
            with guard:
                statuses[str(w)].update(checkpoint=report['report'], checkpoint_sha256=digest)
            return True
        except Exception as e:
            print(f'Worker {w}: checkpoint deferred ({type(e).__name__})', flush=True)
            return False

    def merge(w):
        key = str(w)
        digest = statuses[key].get('checkpoint_sha256')
        if not digest or imported.get(key) == digest:
            return
        cmd = [sys.executable, str(root/'import_colab_audio.py'), str(root), '--workers', key,
               '--rebake', '--incremental', '--rebake-script', str(HERE/'merge_and_rebake.py'),
               '--review-bundle', '/data2/hunt-lab/hexmap/audioxl365m-names-v3']
        # Importer modules are snapshotted alongside it; canonical pipeline stays available to rebake.
        with (root/'imports.log').open('a') as log:
            r = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=240)
        if r.returncode == 0:
            imported[key] = digest
            status['last_import_at'] = time.time()
        elif r.returncode != 75:
            print(f'Worker {w}: import failed ({r.returncode}); checkpoint retained', flush=True)

    save_status()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=3)
    futures = {w: pool.submit(worker, w) for w in range(1, 4)}
    released = set()
    try:
        while not stop.is_set() and time.time() < deadline+600:
            for w in range(1, 4):
                state = statuses[str(w)]['state']
                if state != 'starting' and w not in released:
                    got = retrieve(w)
                    if futures[w].done() and (got or state == 'failed'):
                        try:
                            command(w, 'stop', release_command(w), 180)
                            released.add(w)
                            statuses[str(w)]['runtime_released'] = True
                            if state == 'failed' and not statuses[str(w)].get('checkpoint_sha256'):
                                current = json.loads(claim_path.read_text())
                                rows = json.loads((root/f'worker-{w}-targets.json').read_text())
                                current['videos'] = sorted(set(current['videos'])-{r['youtube_id'] for r in rows})
                                current['cells'] = sorted(set(current['cells'])-{r['cell'] for r in rows})
                                atomic_json(claim_path, current)
                        except Exception as e:
                            print(f'Worker {w}: release deferred ({e})', flush=True)
                merge(w)
            save_status()
            if len(released) == 3 and all(imported.get(str(w)) == statuses[str(w)].get('checkpoint_sha256') for w in released):
                break
            stop.wait(60)
    finally:
        stop.set()
        stop_workers()
        for w in range(1, 4):
            try:
                merge(w)
            except Exception as e:
                print(f'Final import {w}: {type(e).__name__}; durable checkpoint retained', flush=True)
        status['phase'] = 'finished' if all(f.done() for f in futures.values()) else 'stopped'
        status['finished_at'] = time.time()
        if claim_path.exists() and json.loads(claim_path.read_text()).get('run') == str(root):
            claim_path.unlink()
        save_status()
        pool.shutdown(wait=False, cancel_futures=True)
        print('Campaign stopped; checkpoints and status retained at '+str(root), flush=True)


if __name__ == '__main__':
    main()
