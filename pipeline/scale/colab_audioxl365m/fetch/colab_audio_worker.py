"""Small, isolated Colab download worker using the canonical fetcher and encoder.

Upload input.tar.gz containing store.py, fetch_s5_youtube_pilot.py and targets.json.
Returns result.tar.gz; only the local importer writes the shared clip database.
"""
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tarfile
import tempfile
import time
from types import SimpleNamespace


def main():
    mode = os.environ.get('HEXMAP_DOWNLOAD_MODE', 'auto')
    if mode not in ('auto', 'shared', 'sections'):
        raise ValueError('Expected auto, shared or sections download mode')
    suffix = '-sections' if mode == 'sections' else ''
    root = Path('/content/hexmap-worker'+suffix)
    root.mkdir(exist_ok=True)
    with tarfile.open('/content/input'+suffix+'.tar.gz') as t:
        for name in ['store.py', 'fetch_s5_youtube_pilot.py', 'targets.json']:
            (root / name).write_bytes(t.extractfile(name).read())
    sys.path.insert(0, str(root))
    import store
    import fetch_s5_youtube_pilot as fetcher
    probe = json.loads(Path('/content/hexmap-audio-probe/report.json').read_text())
    if not probe['success'] or probe['blocked']:
        raise RuntimeError('This runtime did not pass the control download')
    fetcher.YTDLP = shutil.which('yt-dlp')
    fetcher.NODE = shutil.which('node')
    if not fetcher.NODE or not fetcher.YTDLP:
        raise RuntimeError('The canonical worker requires yt-dlp and Node on PATH')
    targets = json.loads((root / 'targets.json').read_text())
    groups = {}
    for r in targets:
        groups.setdefault(r['youtube_id'], []).append(SimpleNamespace(**r))
    max_videos = int(os.environ.get('HEXMAP_MAX_VIDEOS', '10'))
    max_seconds = int(os.environ.get('HEXMAP_MAX_SECONDS', '900'))
    if not 1 <= max_videos <= 300 or not 60 <= max_seconds <= 21600:
        raise ValueError('Campaign limits: 300 videos and six hours per worker')
    if len(groups) > max_videos or any(len(rows) > 12 for rows in groups.values()):
        raise ValueError('Assigned queue exceeds worker limits')
    out = root / 'result'
    out.mkdir(exist_ok=True)
    if (out / 'result.json').exists():
        raise RuntimeError('Existing output found; download it instead of rerunning requests')
    records, attempts = [], []
    t0 = time.monotonic()
    report = {'worker': os.environ['HEXMAP_WORKER_ID'], 'egress_hash': probe['egress_hash'], 'download_mode': mode,
              'videos_planned': len(groups), 'cells_planned': len(targets),
              'videos_attempted': 0, 'videos_ok': 0, 'cells_ok': 0, 'halted_reason': None,
              'raw_bytes': 0, 'sleep_seconds': [6, 10], 'complete': False,
              'max_seconds': max_seconds, 'started_at': time.time()}
    def checkpoint(final=False):
        report['wall_seconds'] = round(time.monotonic()-t0, 2)
        tmp = out/'result.json.tmp'
        tmp.write_text(json.dumps(dict(report=report, clips=records, attempts=attempts), indent=1))
        tmp.replace(out/'result.json')
        if final or report['videos_attempted'] == 1 or report['videos_attempted'] % 5 == 0:
            archive = Path('/content/result'+suffix+'.tar.gz')
            temp_archive = archive.with_suffix('.gz.tmp')
            with tarfile.open(temp_archive, 'w:gz') as t:
                for f in sorted(out.iterdir()):
                    if f.is_file() and not f.name.endswith('.tmp'):
                        t.add(f, arcname=f.name)
            temp_archive.replace(archive)
    checkpoint()
    with tempfile.TemporaryDirectory(prefix='hexmap-audio-') as temp:
        td = Path(temp)
        for vid, rows in groups.items():
            if time.monotonic()-t0 > max_seconds:
                report['halted_reason'] = 'Worker time budget reached'
                break
            print(f'Worker {report["worker"]}: fetching video {report["videos_attempted"]+1}/{len(groups)}, {len(rows)} target cells', flush=True)
            started = time.monotonic()
            use_full = fetcher.use_full_download(rows, mode)
            full, size, files = None, 0, {}
            if use_full:
                full, size, err = fetcher.fetch_video_full_audio(vid, td)
            else:
                files, err = fetcher.fetch_video_sections(vid, rows, td)
                size = sum(pair[1] for pair in files.values())
            report['videos_attempted'] += 1
            report['raw_bytes'] += size
            blocked = False
            ok = 0
            for r in rows:
                status = 'ok'
                if err:
                    status, blocked = fetcher.classify_yt_error(err)
                else:
                    path = full if use_full else files.get(r.cell, (None, 0))[0]
                    source_start = float(r.start_s or 0)
                    decoded = store.decode_audio_to_opus(path, start_s=source_start if use_full else None,
                                return_start=True, window_s=fetcher.source_window(r)) if path else None
                    if decoded is None:
                        status = 'decode_fail'
                    else:
                        wf, opus, centroid, duration, offset = decoded
                        if not use_full:
                            offset += source_start
                        filename = f'{int(r.cell)}.opus'
                        (out / filename).write_bytes(opus)
                        records.append(dict(cell_id=int(r.cell), row_id=int(r.row), youtube_id=vid,
                            source=r.source, licence=r.licence, caption=r.caption, tax_l1=r.tax_l1,
                            wf_hex=wf.hex(), sc_u8=centroid, duration_s=duration, preview_start_s=offset,
                            file=filename, bytes=len(opus), sha256=hashlib.sha256(opus).hexdigest()))
                        ok += 1
                attempts.append(dict(cell_id=int(r.cell), url=f'https://www.youtube.com/watch?v={vid}',
                    status=status, error=err[-180:] if err else '', elapsed_ms=int((time.monotonic()-started)*1000),
                    bytes_read=size//max(1,len(rows))))
            report['cells_ok'] += ok
            report['videos_ok'] += int(ok > 0)
            for f in td.iterdir():
                if f.is_file():
                    f.unlink()
            if blocked:
                report['halted_reason'] = 'Stopped on first bot-check/rate-limit response'
            checkpoint(final=blocked)
            print(json.dumps(report), flush=True)
            if blocked:
                break
            if report['videos_attempted'] < len(groups):
                time.sleep(random.uniform(6, 10))
    report['complete'] = True
    checkpoint(final=True)
    print('WORKER_RESULT ' + json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
