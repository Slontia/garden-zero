#!/usr/bin/env python3
"""Frozen directory source validation; isolated files and mocked Btrfs queries."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import hashlib,json,os,stat,tempfile,unittest
from unittest.mock import patch
from nas_mirror import Snapshot,Mirror

class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.path=self.root/'20261203-120000';self.path.mkdir();(self.path/'data').mkdir();(self.path/'data/example').write_bytes(b'content')
  files={}
  for name in ('database.dump','configuration.tar'):
   (self.path/name).write_bytes(b'fixture');files[name]=hashlib.sha256(b'fixture').hexdigest()
  self.manifest={'time':self.path.name,'transport_layout':'btrfs-checkpoint-v1','files':files,'checkpoint':{'uuid':'snapshot','source_uuid':'source'},'content':{'data':{'kind':'dir'},'data/example':{'kind':'file','size':7,'sha256':hashlib.sha256(b'content').hexdigest()}}}
  self.manifest['posix']={name:{'uid':(self.path/name).stat().st_uid,'gid':(self.path/name).stat().st_gid,'mode':stat.S_IMODE((self.path/name).stat().st_mode)} for name in self.manifest['content']}
  (self.path/'manifest.json').write_text(json.dumps(self.manifest));(self.path/'COMPLETE').touch()
 def btrfs(self,args,**kw):return 'ro=true\n' if 'property' in args else 'UUID: snapshot\nParent UUID: source\nGeneration: 42\n'
 def test_frozen_source_uses_existing_transaction_protocol(self):
  target=self.root/'target';target.mkdir()
  with patch('nas_mirror.subprocess.check_output',side_effect=self.btrfs),Snapshot(self.path) as source:
   mirror=Mirror(target,self.root/'anchor',b'x'*32,{'fixture':True});mirror.sync(source)
   self.assertEqual(mirror.check()['generation'],1);self.assertEqual((target/'data/example').read_bytes(),b'content')
 def test_mutable_checkpoint_refused(self):
  with patch('nas_mirror.subprocess.check_output',return_value='ro=false\n'):
   with self.assertRaisesRegex(RuntimeError,'read-only'):Snapshot(self.path)
 def test_content_or_identity_change_refused(self):
  (self.path/'data/example').write_bytes(b'changed')
  with patch('nas_mirror.subprocess.check_output',side_effect=self.btrfs):
   with self.assertRaisesRegex(RuntimeError,'content differs'):Snapshot(self.path)
  with patch('nas_mirror.subprocess.check_output',side_effect=lambda a,**k:'ro=true\n' if 'property' in a else 'UUID: other\nParent UUID: source\n'):
   with self.assertRaisesRegex(RuntimeError,'identity'):Snapshot(self.path)
 def test_linked_source_refused(self):
  (self.path/'data/escape').symlink_to('/etc')
  with patch('nas_mirror.subprocess.check_output',side_effect=self.btrfs):
   with self.assertRaisesRegex(RuntimeError,'Linked'):Snapshot(self.path)
 def test_wrong_ownership_is_not_accepted_even_when_bytes_match(self):
  self.manifest['posix']['data/example']['uid']+=1
  (self.path/'manifest.json').write_text(json.dumps(self.manifest))
  with patch('nas_mirror.subprocess.check_output',side_effect=self.btrfs):
   with self.assertRaisesRegex(RuntimeError,'ownership'):Snapshot(self.path)
 def test_hardlink_semantics_are_not_silently_lost(self):
  os.link(self.path/'data/example',self.path/'data/second')
  with patch('nas_mirror.subprocess.check_output',side_effect=self.btrfs):
   with self.assertRaisesRegex(RuntimeError,'Hard-linked'):Snapshot(self.path)

if __name__=='__main__':unittest.main()
