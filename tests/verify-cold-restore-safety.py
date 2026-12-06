#!/usr/bin/env python3
"""Restore path refusal before any container or mounted-target operation."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import hashlib,io,importlib.util,tempfile,unittest
from nas_mirror import Mirror
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('cold_restore',Path(__file__).resolve().parents[1]/'tools/recovery/verify-cold-restore.py')
restore=importlib.util.module_from_spec(spec);spec.loader.exec_module(restore)

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.base=Path(self.tmp.name)
  self.c={k:str(self.base/k) for k in ('data','mount','host','root','hdd_root')}
  for value in self.c.values():Path(value).mkdir()
 def refused(self,path):
  with patch.object(restore.subprocess,'run') as run,patch.object(restore.subprocess,'check_output') as output:
   with self.assertRaises(RuntimeError):restore.verify(self.c,path)
   run.assert_not_called();output.assert_not_called()
 def test_existing_and_relative_work_refused(self):
  self.refused(self.base);self.refused('relative')
 def test_production_and_backup_children_refused(self):
  for value in self.c.values():self.refused(Path(value)/'new-restore')
 def test_linked_parent_refused(self):
  (self.base/'alias').symlink_to(self.base/'data',target_is_directory=True)
  self.refused(self.base/'alias/new-restore')

class Source:
 id='20261203-120000';manifest_sha256='a'*64
 def __init__(self,value=b'dump'):
  self.files={'data/example':b'photo','recovery/database.dump':value,'recovery/configuration.tar':b'config'}
  self.entries={name:{'kind':'dir'} for name in ('data','recovery')}
  self.entries.update({name:{'kind':'file','size':len(data),'sha256':hashlib.sha256(data).hexdigest()} for name,data in self.files.items()})
 def open(self,name):return io.BytesIO(self.files[name])

class RecoveryAudit(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  target=self.root/'target';target.mkdir()
  self.mirror=Mirror(target,self.root/'anchor',b'x'*32,{'fixture':True})
  self.mirror.sync(Source())
 def test_scope_is_explicit_and_does_not_claim_user_file_audit(self):
  (self.mirror.root/'data/example').write_bytes(b'changed outside recovery')
  self.assertEqual(restore.checked_recovery(self.mirror)['scope'],'recovery_artifacts_only')
  with self.assertRaises(RuntimeError):self.mirror.check()
 def test_changed_recovery_bytes_are_refused(self):
  (self.mirror.root/'recovery/database.dump').write_bytes(b'edit')
  with self.assertRaisesRegex(RuntimeError,'Recovery payloads'):restore.checked_recovery(self.mirror)
 def test_unsigned_manifest_changes_are_refused(self):
  p=self.mirror.meta/'manifest.json';p.write_text(p.read_text().replace('20261203-120000','20261203-120001'))
  with self.assertRaisesRegex(RuntimeError,'signature'):restore.checked_recovery(self.mirror)
 def test_incomplete_transaction_is_refused(self):
  def interrupt(event):
   if event=='staged':raise RuntimeError('requested interruption')
  self.mirror.failpoint=interrupt
  with self.assertRaisesRegex(RuntimeError,'requested interruption'):self.mirror.sync(Source(b'next'))
  with self.assertRaisesRegex(RuntimeError,'incomplete'):restore.checked_recovery(self.mirror)
 def test_missing_registration_cannot_initialize_a_target(self):
  empty=self.root/'empty';empty.mkdir();mirror=Mirror(empty,self.root/'missing-anchor',b'x'*32,{'fixture':True})
  with self.assertRaisesRegex(RuntimeError,'committed'):restore.checked_recovery(mirror)
  self.assertEqual(list(empty.iterdir()),[])

if __name__=='__main__':unittest.main()
