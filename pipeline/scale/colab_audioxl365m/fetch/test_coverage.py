import unittest
import pandas as pd
from coverage_queue import select_coverage, active_claims

class CoverageTests(unittest.TestCase):
    def candidates(self):
        return pd.DataFrame([
            dict(cell=i, district=i, youtube_id='shared', score=1., rank=0)
            for i in range(30)
        ] + [dict(cell=100, district=100, youtube_id='empty', score=1., rank=0),
             dict(cell=101, district=101, youtube_id='dead', score=2., rank=0),
             dict(cell=101, district=101, youtube_id='alternate', score=1., rank=1)])
    def test_priorities_caps_alternates_and_filled(self):
        counts=[8]*102;counts[100]=0
        q=select_coverage(self.candidates(), {0}, counts, {'dead'}, {(1,'shared')})
        self.assertEqual(q.iloc[0].cell,100)
        self.assertNotIn(0,q.cell.values);self.assertNotIn(1,q.cell.values)
        self.assertEqual(sum(q.youtube_id=='shared'),12)
        self.assertEqual(q[q.cell==101].iloc[0].youtube_id,'alternate')
        self.assertTrue((q.district_count>=6).any())
        self.assertFalse(q.cell.duplicated().any())
    def test_diversity_does_not_prevent_per_cell_coverage(self):
        q=self.candidates().iloc[:3].copy();q['district']=0
        result=select_coverage(q,set(),[10],used_pairs={(0,'shared')})
        self.assertEqual(len(result),3)
    def test_empty(self):
        self.assertTrue(select_coverage(self.candidates(),set(range(102)),[0]*102).empty)
    def test_cloud_claims_expire(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'claims.json'
            self.assertEqual(active_claims(path, now=1),(set(),set()))
            path.write_text(json.dumps(dict(expires_at=10,videos=['shared'],cells=[2,3])))
            self.assertEqual(active_claims(path, now=9),({'shared'},{2,3}))
            self.assertEqual(active_claims(path, now=10),(set(),set()))

class EncodingTests(unittest.TestCase):
    def test_offset_short_segment_and_invalid_seek(self):
        import tempfile, wave
        import numpy as np
        from pathlib import Path
        from store import decode_audio_to_opus
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'test.wav';sr=16000;t=np.arange(sr*10)/sr
            pcm=np.sin(2*np.pi*440*t)*np.where(t<5,.01,.8)
            with wave.open(str(path),'wb') as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(sr)
                w.writeframes((pcm*32767).astype('<i2').tobytes())
            result=decode_audio_to_opus(path,start_s=2,return_start=True)
            self.assertIsNotNone(result);self.assertEqual(result[3],3)
            self.assertGreaterEqual(result[4],5)
            short=decode_audio_to_opus(path,start_s=2,window_s=1,return_start=True)
            self.assertAlmostEqual(short[3],1);self.assertEqual(short[4],2)
            early=decode_audio_to_opus(path,start_s=0.1,window_s=1,return_start=True)
            self.assertEqual(early[4],0.1)
            self.assertIsNone(decode_audio_to_opus(path,start_s=200,return_start=True))

if __name__=='__main__':unittest.main()
