import contextlib
import fcntl
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import import_colab_audio as importer
import store
from fetch_s5_youtube_pilot import use_full_download


class ColabImportTests(unittest.TestCase):
    def test_long_recordings_use_sections(self):
        early = [SimpleNamespace(start_s=10*i, end_s=10*i+8) for i in range(6)]
        late = early+[SimpleNamespace(start_s=30000, end_s=30008)]
        self.assertTrue(use_full_download(early))
        self.assertFalse(use_full_download(late))
        self.assertFalse(use_full_download(early, 'sections'))
        self.assertTrue(use_full_download(late, 'shared'))

    def fixture(self, root, change=None):
        target = dict(cell=1, row=42, youtube_id='abcdefghijk', start_s=10, end_s=15,
                      source='YouTube', licence='', caption='Test speech', tax_l1='Speech')
        opus = b'OggS' + b'fixture'*40
        clip = dict(cell_id=1, row_id=42, youtube_id='abcdefghijk', file='1.opus',
                    bytes=len(opus), sha256=hashlib.sha256(opus).hexdigest(), wf_hex=(b'\x80'*32).hex(),
                    sc_u8=128, duration_s=3, preview_start_s=10)
        if change:
            clip.update(change)
        result = dict(report=dict(worker='1', cells_ok=1), clips=[clip], attempts=[dict(
            cell_id=1, url='https://www.youtube.com/watch?v=abcdefghijk', status='ok',
            error='', bytes_read=1024, elapsed_ms=100)])
        archive = root/'worker-1-result.tar.gz'
        with tarfile.open(archive, 'w:gz') as t:
            for name, payload in [('result.json', json.dumps(result).encode()), ('1.opus', opus)]:
                info = tarfile.TarInfo(name); info.size = len(payload)
                t.addfile(info, io.BytesIO(payload))
        (root/'worker-1-targets.json').write_text(json.dumps([target]))
        return archive, [target]

    def test_rejects_corrupt_or_mismatched_clip(self):
        for change in [dict(sha256='invalid'), dict(row_id=43), dict(preview_start_s=14), dict(file='../1.opus')]:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as td:
                archive, targets = self.fixture(Path(td), change)
                with self.assertRaises(ValueError):
                    importer.read_result(archive, targets)

    def test_import_is_idempotent_and_retains_offset(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); build = root/'build'; fetch = build/'fetch'; plan = build/'sample_plan'
            fetch.mkdir(parents=True); (build/'base/text').mkdir(parents=True); (plan/'tables').mkdir(parents=True)
            np.save(build/'base/text/cell_district.i32.npy', np.array([0, 0, 1], dtype=np.int32))
            np.save(plan/'tables/has_clip.npy', np.array([True, False, False]))
            self.fixture(root)
            with patch.multiple(store, BUILD_ROOT=build, FETCH_ROOT=fetch, SP_ROOT=plan,
                                SHARDS_DIR=fetch/'shards', DB_PATH=fetch/'state.db'), \
                 patch.object(sys, 'argv', ['import', str(root), '--workers', '1']), \
                 contextlib.redirect_stdout(io.StringIO()):
                importer.main()
                importer.main()
                with (fetch/'yt_drip.lock').open('a') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with self.assertRaises(SystemExit) as cm:
                        importer.main()
                    self.assertEqual(cm.exception.code, 75)
            db = sqlite3.connect(fetch/'state.db')
            self.assertEqual(db.execute('SELECT count(*) FROM clips').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM attempts').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT preview_start_s FROM clips').fetchone()[0], 10)
            self.assertEqual(json.loads((root/'import_report.json').read_text())['skipped_existing'], 1)
            db.close()

    def test_failed_rebake_is_retried_without_new_clips(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);build=root/'build';fetch=build/'fetch';plan=build/'sample_plan'
            fetch.mkdir(parents=True);(build/'base/text').mkdir(parents=True);(plan/'tables').mkdir(parents=True)
            np.save(build/'base/text/cell_district.i32.npy',np.array([0,0,1],dtype=np.int32))
            np.save(plan/'tables/has_clip.npy',np.array([True,False,False]))
            self.fixture(root)
            with patch.multiple(store,BUILD_ROOT=build,FETCH_ROOT=fetch,SP_ROOT=plan,SHARDS_DIR=fetch/'shards',DB_PATH=fetch/'state.db'), \
                 patch.object(sys,'argv',['import',str(root),'--workers','1','--rebake','--incremental']), \
                 patch.object(importer.subprocess,'run',side_effect=[subprocess.CalledProcessError(1,'rebake'),None]) as rebake, \
                 contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(subprocess.CalledProcessError):importer.main()
                self.assertTrue((root/'rebake_pending').exists())
                importer.main()
                self.assertEqual(rebake.call_count,2)
                self.assertFalse((root/'rebake_pending').exists())


if __name__ == '__main__':
    unittest.main()
