#!/usr/bin/env python3
"""Optional cache identity, scope, capacity and stale Compose bindings."""
import sys,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_cache as cache
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);p=Path(self.tmp.name)
  self.c={k:str(p/k) for k in ('root','host','data','mount')}
  for q in self.c.values():Path(q).mkdir()
  self.p=p/'models';self.p.mkdir();self.c['cache_storage']={'machine_learning':{'path':str(self.p),'uuid':'fixture','inode':self.p.stat().st_ino,'minimum_free':100}}
 def mount(self,uuid='fixture',options='rw'):
  return patch('nas_cache.subprocess.check_output',return_value=json.dumps({'filesystems':[{'uuid':uuid,'options':options}]}))
 def test_valid_external_cache_and_environment(self):
  with self.mount():self.assertEqual(cache.verify(self.c,'machine_learning'),self.p)
  self.assertEqual(cache.environment(self.c)['NAS_ML_CACHE'],str(self.p))
 def test_dropped_replaced_or_readonly_filesystem_rejected(self):
  for uuid,opts in [('other','rw'),('fixture','ro')]:
   with self.mount(uuid,opts),self.assertRaises(RuntimeError):cache.verify(self.c,'machine_learning')
  self.c['cache_storage']['machine_learning']['inode']+=1
  with self.mount(),self.assertRaises(RuntimeError):cache.verify(self.c,'machine_learning')
 def test_missing_linked_and_user_data_cache_rejected(self):
  self.p.rmdir()
  with self.assertRaises(RuntimeError):cache.verify(self.c,'machine_learning')
  self.p.symlink_to(self.c['data'])
  with self.assertRaises(RuntimeError):cache.verify(self.c,'machine_learning')
  self.c['cache_storage']['machine_learning']['path']=self.c['data']+'/cache'
  with self.assertRaises(RuntimeError):cache.path(self.c,'machine_learning')
 def test_unrelated_service_does_not_require_optional_cache(self):
  self.p.rmdir();cache.verify_services(self.c,['meta'])
  with self.assertRaises(RuntimeError):cache.verify_services(self.c,['immich-machine-learning'])
 def test_low_capacity_and_unknown_key_rejected(self):
  with self.mount(),patch('nas_cache.shutil.disk_usage',return_value=Mock(free=99)),self.assertRaises(RuntimeError):cache.verify(self.c,'machine_learning')
  self.c['cache_storage']['typo']={}
  with self.assertRaises(RuntimeError):cache.environment(self.c)
 def test_stale_compose_bind_rejected(self):
  definition={'services':{'immich-machine-learning':{'volumes':[{'type':'bind','source':str(self.p),'target':'/cache'}]}}}
  cache.validate_bindings(self.c,definition)
  definition['services']['immich-machine-learning']['volumes'][0]['source']=self.c['host']+'/cache/ml'
  with self.assertRaises(RuntimeError):cache.validate_bindings(self.c,definition)
if __name__=='__main__':unittest.main()
