"""Shared store, seekable ffmpeg Opus encoder, rate limiter, and district K=6 quilt tracker."""
from __future__ import annotations

import gzip
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.parse
from collections import defaultdict
from pathlib import Path

import imageio_ffmpeg
import numpy as np

BUILD_ROOT = Path("/data2/hunt-lab/hexmap/build/audioxl365m")
BUNDLE_ROOT = Path("/data2/hunt-lab/hexmap/audioxl365m")
SP_ROOT = BUILD_ROOT / "sample_plan"
FETCH_ROOT = BUILD_ROOT / "fetch_quilt"
SHARDS_DIR = FETCH_ROOT / "shards"
DB_PATH = FETCH_ROOT / "state.db"

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
YTDLP = "/data2/hunt-lab/hexmap/build/audioxl365m/fetch-env/bin/yt-dlp"
NODE = "/home/enjalot/.nvm/versions/node/v24.22.1/bin/node"
UA = "Mozilla/5.0 (compatible; latent-space-audio-map/0.1; +https://enjalot.github.io/latent-space/)"
SHM_TMP = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None

# Dead or adult/NSFW hosts skipped immediately (cells fall back to next candidate / district backup)
DENY_HOSTS_EXACT = {
    "clips-media-assets2.twitch.tv",  # confirmed 403 dead in audit
    "cdn1.watchmygf.me",
    "watchmygf.me",
    "faapy.com",
    "endchan.org",
}
DENY_HOST_RE = re.compile(
    r"(?:porn|xxx|xvideos|xhamster|xnxx|redtube|youporn|chaturbate|spankbang|stripchat|"
    r"eporner|tube8|tnaflix|onlyfans|hentai|brazzers|watchmygf|faapy|erome|motherless|"
    r"nhentai|rule34|bongacams|cam4|adult|nsfw|sexvideo|sexclip|pornhub)",
    re.IGNORECASE,
)


def is_denied_host(host: str | None) -> bool:
    if not host:
        return True
    h = host.lower().strip()
    if h in DENY_HOSTS_EXACT:
        return True
    return bool(DENY_HOST_RE.search(h))


def quote_url(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    host = p.netloc.encode("idna").decode() if any(ord(ch) > 127 for ch in p.netloc) else p.netloc
    return urllib.parse.urlunsplit((
        p.scheme,
        host,
        urllib.parse.quote(p.path, safe="/%:@!$&'()*+,;=~"),
        urllib.parse.quote(p.query, safe="=&%:/?@!$'()*+,;~"),
        p.fragment,
    ))


def hf_token() -> str:
    return os.environ.get("HF_TOKEN") or (Path.home() / ".cache/huggingface/token").read_text().strip()


def aud_revision() -> str:
    return json.loads((BUILD_ROOT / "manifest.json").read_text())["aud_revision"]


def _spectral_centroid_u8(clip: np.ndarray, sr: int = 16000) -> int:
    if len(clip) < 64:
        return 128
    # Compute power-weighted mean frequency over the 3s clip
    spec = np.abs(np.fft.rfft(clip * np.hanning(len(clip))))
    freqs = np.fft.rfftfreq(len(clip), d=1.0 / sr)
    denom = float(spec.sum())
    sc_hz = float(np.dot(freqs, spec) / denom) if denom > 1e-9 else 1000.0
    sc_u8 = int(np.clip((np.log2(max(sc_hz, 100.0) / 100.0) / np.log2(80.0)) * 255.0, 0, 255))
    return sc_u8


def decode_audio_to_opus(
    src: bytes | Path,
    *,
    start_s: float | None = None,
    duration_s: float = 3.0,
    n_bins: int = 32,
    spectral_centroid_hz: float | None = None,
    ext_hint: str = ".bin",
    return_start: bool = False,
    window_s: float = 8.0,
) -> tuple[bytes, bytes, int, float] | tuple[bytes, bytes, int, float, float] | None:
    """Decode audio bytes or a local file into (wf_32u8, opus_ogg_bytes, sc_u8, actual_dur_s).

    With return_start, append the chosen start time in the input file. window_s bounds
    decoding to the source segment, even when it is shorter than the requested preview.
    Always uses a RAM-backed temp file in /dev/shm when given raw bytes so container formats
    with trailing moov atoms (m4a, mp4, mov, 3gp) remain seekable by ffmpeg.
    """
    tmp_path: Path | None = None
    try:
        if isinstance(src, (bytes, bytearray, memoryview)):
            if len(src) < 128:
                return None
            fd, name = tempfile.mkstemp(prefix="aud_", suffix=ext_hint, dir=SHM_TMP)
            tmp_path = Path(name)
            with os.fdopen(fd, "wb") as f:
                f.write(src)
            in_path = str(tmp_path)
        else:
            in_path = str(src)

        decoded_start = float(start_s) if start_s is not None and np.isfinite(start_s) and start_s > 0 else 0.0
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "error"]
        if start_s is not None and np.isfinite(start_s) and start_s > 0:
            cmd += ["-ss", f"{float(start_s):.6f}"]
        cmd += ["-i", in_path, "-t", str(max(0.01, min(8.0, window_s))), "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"]
        p_dec = subprocess.run(cmd, capture_output=True, timeout=20)
        # If seeking past EOF (e.g. truncated stream), retry from start of file
        if (p_dec.returncode != 0 or len(p_dec.stdout) < 4000) and start_s and start_s > 0:
            if return_start: return None  # do not misidentify a different moment as the requested source segment
            cmd2 = [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", in_path,
                    "-t", "8", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"]
            decoded_start = 0.0
            p_dec = subprocess.run(cmd2, capture_output=True, timeout=20)
        if p_dec.returncode != 0 or len(p_dec.stdout) < 4000:
            return None

        pcm = np.frombuffer(p_dec.stdout, dtype=np.float32)
        if not np.isfinite(pcm).all():
            pcm = np.nan_to_num(pcm, nan=0.0, posinf=0.0, neginf=0.0)
        sr = 16000
        win = int(duration_s * sr)
        best_s = 0
        if len(pcm) > win:
            step = sr // 2
            best_e, best_s = -1.0, 0
            for s in range(0, len(pcm) - win + 1, step):
                seg = pcm[s:s + win]
                e = float(np.dot(seg, seg))
                if e > best_e:
                    best_e, best_s = e, s
            clip = pcm[best_s:best_s + win]
        else:
            clip = pcm

        # Reject completely silent clips
        if float(np.sqrt(np.mean(clip * clip) + 1e-12)) < 1e-5:
            return None

        bins = np.array_split(clip, n_bins)
        rms = np.array([float(np.sqrt(np.mean(b * b) + 1e-12)) if len(b) else 0.0 for b in bins], dtype=np.float32)
        peak = float(rms.max())
        wf_u8 = np.clip(np.rint(rms / max(peak, 1e-6) * 255.0), 0, 255).astype(np.uint8).tobytes()

        if spectral_centroid_hz is not None and np.isfinite(spectral_centroid_hz) and spectral_centroid_hz > 0:
            sc_u8 = int(np.clip((np.log2(max(float(spectral_centroid_hz), 100.0) / 100.0) / np.log2(80.0)) * 255.0, 0, 255))
        else:
            sc_u8 = _spectral_centroid_u8(clip, sr)

        dur_actual = len(clip) / float(sr)
        fade_out_st = max(0.0, dur_actual - 0.05)
        p_enc = subprocess.run(
            [
                FFMPEG, "-hide_banner", "-loglevel", "error",
                "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                "-af", f"afade=t=in:st=0:d=0.04,afade=t=out:st={fade_out_st:.3f}:d=0.05",
                "-c:a", "libopus", "-b:a", "20k", "-vbr", "on", "-application", "audio",
                "-f", "ogg", "pipe:1",
            ],
            input=clip.astype("<f4").tobytes(),
            capture_output=True,
            timeout=15,
        )
        if p_enc.returncode != 0 or len(p_enc.stdout) < 200:
            return None
        result = (wf_u8, p_enc.stdout, sc_u8, dur_actual)
        return (*result, decoded_start + best_s / sr) if return_start else result
    except Exception:
        return None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


class QuiltStore:
    """Thread-safe SQLite + append-only 64 MiB Opus shard store with live K=6 district tracking."""

    SHARD_CAP = 64 * 1024 * 1024

    def __init__(self, target_k: int = 6, shard_base: int = 0):
        FETCH_ROOT.mkdir(parents=True, exist_ok=True)
        SHARDS_DIR.mkdir(parents=True, exist_ok=True)
        self.target_k = target_k
        self.shard_base = shard_base
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(DB_PATH), timeout=60, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=60000")
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS clips (
                cell_id     INTEGER PRIMARY KEY,
                district    INTEGER NOT NULL,
                tier        TEXT NOT NULL,
                row_id      INTEGER,
                audio_id    INTEGER,
                source      TEXT,
                licence     TEXT,
                caption     TEXT,
                tax_l1      TEXT,
                shard       INTEGER NOT NULL,
                offset      INTEGER NOT NULL,
                length      INTEGER NOT NULL,
                wf          BLOB NOT NULL,
                sc_u8       INTEGER NOT NULL,
                duration_s  REAL,
                fetched_at  REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS attempts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                cell_id     INTEGER NOT NULL,
                tier        TEXT NOT NULL,
                host        TEXT,
                url         TEXT,
                status      TEXT NOT NULL,
                http_code   INTEGER,
                error       TEXT,
                bytes_read  INTEGER,
                elapsed_ms  INTEGER,
                tried_at    REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_attempts_cell ON attempts(cell_id);
            CREATE TABLE IF NOT EXISTS hosts (
                host            TEXT PRIMARY KEY,
                ok_n            INTEGER NOT NULL DEFAULT 0,
                fail_n          INTEGER NOT NULL DEFAULT 0,
                consec_fail     INTEGER NOT NULL DEFAULT 0,
                blocked_reason  TEXT,
                updated_at      REAL NOT NULL
            );
        """)
        self.conn.commit()

        columns = {r[1] for r in self.conn.execute("PRAGMA table_info(clips)")}
        if "preview_start_s" not in columns:
            self.conn.execute("ALTER TABLE clips ADD COLUMN preview_start_s REAL")
            self.conn.commit()

        # Load base map district + already-packed cells
        self.dist = np.load(BUILD_ROOT / "base/text/cell_district.i32.npy")
        self.n_districts = int(self.dist.max()) + 1
        self.base_has = np.load(SP_ROOT / "tables/has_clip.npy")
        self.district_counts = np.bincount(
            self.dist, weights=self.base_has.astype(np.int64), minlength=self.n_districts
        ).astype(np.int32)

        # Load already-fetched clips from DB
        self.fetched_cells: set[int] = set()
        for (cid, d) in self.conn.execute("SELECT cell_id, district FROM clips"):
            self.fetched_cells.add(int(cid))
            if not self.base_has[cid]:
                self.district_counts[int(d)] += 1

        # Load blocked hosts from DB
        self.blocked_hosts: dict[str, str] = {}
        self.host_stats: dict[str, list[int]] = {}  # host -> [ok, fail, consec_fail]
        for h, ok_n, fail_n, cf, br in self.conn.execute(
            "SELECT host, ok_n, fail_n, consec_fail, blocked_reason FROM hosts"
        ):
            self.host_stats[h] = [ok_n, fail_n, cf]
            if br:
                self.blocked_hosts[h] = br

        # Open current append-only shard within [shard_base, shard_base + 999]
        existing = sorted(
            p for p in SHARDS_DIR.glob("extra_*.opuspack")
            if self.shard_base <= int(p.stem.split("_")[1]) < self.shard_base + 1000
        )
        if existing:
            last = existing[-1]
            self.shard_id = int(last.stem.split("_")[1])
            self.shard_path = last
            self.shard_offset = last.stat().st_size
            if self.shard_offset >= self.SHARD_CAP:
                self.shard_id += 1
                self.shard_path = SHARDS_DIR / f"extra_{self.shard_id:04d}.opuspack"
                self.shard_offset = 0
        else:
            self.shard_id = self.shard_base
            self.shard_path = SHARDS_DIR / f"extra_{self.shard_id:04d}.opuspack"
            self.shard_offset = 0
        self._shard_fp = open(self.shard_path, "ab")
        self._pending_commits = 0

    def has_cell(self, cell_id: int) -> bool:
        return bool(self.base_has[cell_id]) or (cell_id in self.fetched_cells)

    def district_needs(self, district: int) -> int:
        return max(0, self.target_k - int(self.district_counts[district]))

    def is_host_blocked(self, host: str) -> bool:
        if is_denied_host(host):
            return True
        return host in self.blocked_hosts

    def save_clip(
        self,
        *,
        cell_id: int,
        tier: str,
        row_id: int,
        audio_id: int | None,
        source: str,
        licence: str,
        caption: str,
        tax_l1: str,
        wf: bytes,
        opus: bytes,
        sc_u8: int,
        duration_s: float,
        preview_start_s: float | None = None,
    ) -> bool:
        with self._lock:
            if self.has_cell(cell_id):
                return False
            d = int(self.dist[cell_id])
            if self.shard_offset + len(opus) > self.SHARD_CAP and self.shard_offset > 0:
                self._shard_fp.flush()
                self._shard_fp.close()
                self.shard_id += 1
                self.shard_path = SHARDS_DIR / f"extra_{self.shard_id:04d}.opuspack"
                self._shard_fp = open(self.shard_path, "ab")
                self.shard_offset = 0
            off = self.shard_offset
            self._shard_fp.write(opus)
            self._shard_fp.flush()
            self.shard_offset += len(opus)

            self.conn.execute(
                """INSERT OR IGNORE INTO clips
                   (cell_id, district, tier, row_id, audio_id, source, licence, caption, tax_l1,
                    shard, offset, length, wf, sc_u8, duration_s, fetched_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    cell_id, d, tier, int(row_id), int(audio_id) if audio_id is not None else None,
                    (source or "")[:80], (licence or "")[:60], (caption or "")[:140], (tax_l1 or "")[:60],
                    self.shard_id, off, len(opus), wf, int(sc_u8), float(duration_s), time.time(),
                ),
            )
            if preview_start_s is not None:
                self.conn.execute("UPDATE clips SET preview_start_s=? WHERE cell_id=?", (float(preview_start_s), cell_id))
            self.fetched_cells.add(cell_id)
            self.district_counts[d] += 1
            self.conn.commit()
            return True

    def record_attempt(
        self,
        *,
        cell_id: int,
        tier: str,
        host: str,
        url: str,
        status: str,
        http_code: int | None = None,
        error: str = "",
        bytes_read: int = 0,
        elapsed_ms: int = 0,
        block_on_consec: int = 4,
    ) -> str | None:
        """Record attempt & update per-host circuit breaker. Returns block reason if host just tripped."""
        now = time.time()
        tripped = None
        with self._lock:
            self.conn.execute(
                """INSERT INTO attempts
                   (cell_id, tier, host, url, status, http_code, error, bytes_read, elapsed_ms, tried_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (cell_id, tier, host, (url or "")[:300], status, http_code, (error or "")[:180],
                 int(bytes_read), int(elapsed_ms), now),
            )
            if host and host not in ("huggingface.co", "www.youtube.com"):
                st = self.host_stats.setdefault(host, [0, 0, 0])
                if status == "ok":
                    st[0] += 1
                    st[2] = 0
                else:
                    st[1] += 1
                    # Count blockish / transport errors toward circuit breaker
                    if http_code in (403, 429, 500, 502, 503, 520, 521, 522, 525) or status in ("error", "timeout"):
                        st[2] += 1
                    else:
                        # 404/410/decode-fail: increment fail_n but don't fast-trip on 2 404s
                        pass
                    if http_code == 429 and st[2] >= 2:
                        tripped = f"429 burst ({st[2]} consec)"
                    elif st[2] >= block_on_consec:
                        tripped = f"consec_fail={st[2]} (last={status}/{http_code})"
                    elif (st[0] + st[1]) >= 15 and st[1] / (st[0] + st[1]) > 0.90:
                        tripped = f"high_fail_rate={st[1]}/{st[0]+st[1]}"
                if tripped and host not in self.blocked_hosts:
                    self.blocked_hosts[host] = tripped
                self.conn.execute(
                    """INSERT INTO hosts (host, ok_n, fail_n, consec_fail, blocked_reason, updated_at)
                       VALUES (?,?,?,?,?,?)
                       ON CONFLICT(host) DO UPDATE SET
                         ok_n=excluded.ok_n, fail_n=excluded.fail_n, consec_fail=excluded.consec_fail,
                         blocked_reason=COALESCE(hosts.blocked_reason, excluded.blocked_reason),
                         updated_at=excluded.updated_at""",
                    (host, st[0], st[1], st[2], self.blocked_hosts.get(host), now),
                )
            self.conn.commit()
        return tripped

    def flush(self) -> None:
        with self._lock:
            self._shard_fp.flush()
            self.conn.commit()
            self._pending_commits = 0

    def stats_line(self) -> str:
        with self._lock:
            d6 = int((self.district_counts >= self.target_k).sum())
            d1 = int((self.district_counts >= 1).sum())
            tot_clips = int(self.base_has.sum()) + len(self.fetched_cells)
            return (
                f"clips={tot_clips:,} (+{len(self.fetched_cells):,} new) | "
                f"districts>=1:{d1:,} >=6:{d6:,}/{self.n_districts:,} | "
                f"blocked_hosts={len(self.blocked_hosts)}"
            )

    def close(self) -> None:
        self.flush()
        self._shard_fp.close()
        self.conn.close()


class HostRateLimiter:
    """Enforces max 1 concurrent request and >= min_interval_s spacing per host."""

    def __init__(self, min_interval_s: float = 1.2):
        self.min_interval_s = min_interval_s
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._last: dict[str, float] = defaultdict(float)

    def acquire(self, host: str) -> threading.Lock:
        with self._guard:
            lk = self._locks.get(host)
            if lk is None:
                lk = threading.Lock()
                self._locks[host] = lk
        lk.acquire()
        wait = self._last[host] + self.min_interval_s - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        return lk

    def release(self, host: str, lk: threading.Lock, extra_cooldown_s: float = 0.0) -> None:
        self._last[host] = time.monotonic() + extra_cooldown_s
        lk.release()
