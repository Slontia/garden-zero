#!/usr/bin/env python3
"""Isolated redeployment preservation and durable queue contracts; no production writes."""
import importlib.util,json,sys,tempfile,unittest
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lib'))
spec=importlib.util.spec_from_file_location('prepare_services',ROOT/'lib/prepare-services.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.host=Path(self.tmp.name);(self.host/'config').mkdir();(self.host/'state').mkdir()
  self.c={'host':str(self.host),'ml_enabled':True};self.path=self.host/'config/immich.json'
 def test_new_instance_has_multilingual_search_and_queue_directory(self):
  m.prepare_immich(self.c)
  self.assertTrue(json.loads(self.path.read_text())['machineLearning']['clip']['modelName'].startswith('XLM-'))
  self.assertTrue((self.host/'state/immich-queue').is_dir())
 def test_redeployment_preserves_custom_model_and_identity_byte_for_byte(self):
  value={'machineLearning':{'enabled':False,'urls':['https://ml.example.invalid'],'clip':{'modelName':'custom-model','enabled':False}},'oauth':{'clientSecret':'fixture-only'}}
  original=json.dumps(value).encode();self.path.write_bytes(original)
  m.prepare_immich(self.c);m.prepare_immich(self.c)
  self.assertEqual(self.path.read_bytes(),original)
 def test_existing_default_is_not_silently_switched(self):
  original=json.dumps({'machineLearning':{'enabled':True,'urls':['http://immich-machine-learning:3003']}})
  self.path.write_text(original);m.prepare_immich(self.c);self.assertEqual(self.path.read_text(),original)
 def test_invalid_existing_settings_are_not_overwritten(self):
  for value in ('[]','broken',json.dumps({'machineLearning':{'enabled':'false','urls':[]}})):
   self.path.write_text(value)
   with self.assertRaises((ValueError,RuntimeError)):m.prepare_immich(self.c)
   self.assertEqual(self.path.read_text(),value)
 def test_symlink_state_refused(self):
  (self.host/'state/immich-queue').symlink_to(self.host/'config',target_is_directory=True)
  with self.assertRaises(RuntimeError):m.prepare_immich(self.c)
  self.assertFalse(self.path.exists())
 def test_queue_declaration_keeps_jobs_across_recreation(self):
  import yaml
  cache=yaml.safe_load((ROOT/'compose/nas.yml').read_text())['services']['cache']
  args=cache['command'];self.assertEqual(args[args.index('--appendonly')+1],'yes');self.assertEqual(args[args.index('--appendfsync')+1],'everysec');self.assertEqual(args[args.index('--maxmemory-policy')+1],'noeviction')
  volume=next(v for v in cache['volumes'] if v['target']=='/data')
  self.assertEqual(volume['source'],'${NAS_HOST}/state/immich-queue');self.assertFalse(volume['bind']['create_host_path'])
if __name__=='__main__':unittest.main()
