"""Bounded CPU-runtime feasibility test; run with colab exec, then download the report.

One three-second control excerpt, no account cookies, no retries on a block.
The control was successfully downloaded by the local sampler on 2026-12-12.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile


def main():
    root = Path('/content/hexmap-audio-probe')
    root.mkdir(exist_ok=True)
    t0 = time.monotonic()
    print('Preparing a bounded CPU-only YouTube control download', flush=True)
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q',
                    'yt-dlp[default]==2026.11.23', 'imageio-ffmpeg'], check=True)
    import imageio_ffmpeg
    node = shutil.which('node')
    if node and int(subprocess.check_output([node, '--version'], text=True).strip().lstrip('v').split('.')[0]) >= 20:
        runtime = 'node:' + node
    else:
        # Official Deno release; avoid a remote install script or an unverified third-party package.
        archive = root / 'deno.zip'
        urllib.request.urlretrieve('https://github.com/denoland/deno/releases/download/v2.6.0/deno-x86_64-unknown-linux-gnu.zip', archive)
        with zipfile.ZipFile(archive) as z:
            (root / 'deno').write_bytes(z.read('deno'))
        (root / 'deno').chmod(0o700)
        runtime = 'deno:' + str(root / 'deno')
    try:
        with urllib.request.urlopen('https://api.ipify.org', timeout=15) as r:
            egress = hashlib.sha256(r.read().strip()).hexdigest()[:12]
    except Exception:
        egress = None
    report = {'control_video': '73kRRmudKUY', 'egress_hash': egress,
              'cpu_count': os.cpu_count(), 'js_runtime': runtime,
              'yt_dlp': subprocess.check_output([sys.executable, '-m', 'yt_dlp', '--version'], text=True).strip()}
    print(json.dumps(report), flush=True)
    cmd = [sys.executable, '-m', 'yt_dlp', '--ignore-config', '--no-playlist',
           '--quiet', '--socket-timeout', '20', '--retries', '0', '--fragment-retries', '0',
           '--extractor-retries', '0', '--js-runtimes', runtime,
           '--ffmpeg-location', imageio_ffmpeg.get_ffmpeg_exe(),
           '-f', 'bestaudio[ext=webm]/bestaudio[ext=m4a]/bestaudio',
           '--download-sections', '*0-3', '-o', str(root / 'control.%(ext)s'),
           'https://www.youtube.com/watch?v=73kRRmudKUY']
    started = time.monotonic()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
        err = (p.stderr or p.stdout or '').strip()
        blocked = bool(re.search(r'429|too many requests|sign in to confirm|not a bot|captcha|rate.limit|temporarily blocked', err, re.I))
        files = [f for f in root.glob('control.*') if f.is_file()]
        report.update(returncode=p.returncode, blocked=blocked,
                      success=p.returncode == 0 and any(f.stat().st_size > 200 for f in files),
                      bytes=sum(f.stat().st_size for f in files), error=err[-1800:])
    except subprocess.TimeoutExpired:
        report.update(success=False, blocked=False, error='100-second control timeout')
    report.update(download_seconds=round(time.monotonic()-started, 2), total_seconds=round(time.monotonic()-t0, 2))
    (root / 'report.json').write_text(json.dumps(report, indent=2))
    print('CONTROL_RESULT ' + json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
