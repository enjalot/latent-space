import json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import audio_name_api as api
from audio_name_evidence import label_from_evidence

class NamingTests(unittest.TestCase):
 def test_crowd_not_sport(self):
  label,_,method=label_from_evidence(['A crowd of people shout.']*6,[],'Sports  -  recreation')
  self.assertEqual(label,'Crowd voices and shouts')
 def test_only_supported_instruments(self):
  label,_,_=label_from_evidence(['Electronic tones beep.']*6,[],'Music')
  self.assertNotIn('Synthesizer',label)
 def test_language_requires_agreement(self):
  caps=['A speaker speaks.']*6
  self.assertFalse(label_from_evidence(caps,[('French',.3)],'Speech')[0].startswith('French'))
  self.assertTrue(label_from_evidence(caps,[('French',.8)],'Speech')[0].startswith('French'))
 def test_names_validate_all_ids(self):
  with self.assertRaises(ValueError):api.parse_names({'content':'{"items":[]}'},{1})
  with self.assertRaises(ValueError):api.parse_names({'content':'{"items":[{"id":1,"name":"Sound and","confidence":"high"}]}'},{1})
  self.assertEqual(api.parse_names({'content':'{"items":[{"id":1,"name":"Conversational Q&A","confidence":"high"}]}'},{1})[1]['name'],'Conversational Q&A')
 def test_preflight_cap_and_cache(self):
  class Reply:
   ok=True
   def json(self):return {'choices':[{'message':{'content':'{"items":[]}'}}],'usage':{'cost':.00001,'prompt_tokens':10,'completion_tokens':5},'model':api.MODEL}
  with tempfile.TemporaryDirectory() as td, patch.object(api,'RUN',Path(td)),patch.object(api,'load_openrouter_key',lambda:'test'),patch.object(api.requests,'post',return_value=Reply()) as post:
   c=api.Client();c.call('test','hello');c.call('test','hello');self.assertEqual(post.call_count,1)
   with sqlite3.connect(c.db) as db:db.execute('UPDATE calls SET charged=?',(4.99999,))
   with self.assertRaises(api.BudgetError):c.call('blocked','new request')
   self.assertEqual(post.call_count,1)
 def test_ambiguous_request_reservation_is_kept(self):
  with tempfile.TemporaryDirectory() as td,patch.object(api,'RUN',Path(td)),patch.object(api,'load_openrouter_key',lambda:'test'),patch.object(api.requests,'post',side_effect=TimeoutError):
   c=api.Client()
   with self.assertRaises(TimeoutError):c.call('test','hello')
   self.assertGreater(c.total(),0)
   with self.assertRaises(RuntimeError):c.call('test','hello')

if __name__=='__main__':unittest.main()
