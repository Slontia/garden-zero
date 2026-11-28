#!/usr/bin/env python3
"""Parent chain tests with synthetic metadata; no filesystem/cloud operations."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import copy,unittest,tempfile,json
from unittest.mock import patch
from nas_stream_restore import chain,restore_files
from nas_stream import IntegrityError
A='a'*32;B='b'*32
class Repository:
 def __init__(self,rows):self.rows=rows
 def manifest(self,key):return self.rows[key]
class Tests(unittest.TestCase):
 def files(self):
  parent={'source_uuid':'source','filesystem_uuid':'fs','snapshot_uuid':'snapshot-a'}
  return {A:{'id':A,'sequence':1,'resource':'data','parent':None,'previous':None,'producer':parent},B:{'id':B,'sequence':2,'resource':'data','parent':A,'previous':A,'producer':{**parent,'snapshot_uuid':'snapshot-b','parent_uuid':'snapshot-a'}}}
 def test_order_baseline_before_increment(self):self.assertEqual([v['id'] for v in chain(Repository(self.files()),B,resource='data')],[A,B])
 def test_wrong_parent_uuid_refused(self):
  rows=self.files();rows[B]['producer']['parent_uuid']='foreign'
  with self.assertRaises(IntegrityError):chain(Repository(rows),B,resource='data')
 def test_wrong_resource_refused(self):
  with self.assertRaises(IntegrityError):chain(Repository(self.files()),B,resource='configuration')
 def test_noncontiguous_history_refused(self):
  rows=self.files();rows[B]['sequence']=3
  with self.assertRaises(IntegrityError):chain(Repository(rows),B,resource='data')
 def test_cycles_refused(self):
  rows=self.files();rows[A]['parent']=B
  with self.assertRaises(IntegrityError):chain(Repository(rows),B,resource='data')
 def test_explicit_chain_memory_budget(self):
  with self.assertRaises(IntegrityError):chain(Repository(self.files()),B,resource='data',maximum=1)
 def test_source_filesystem_cannot_be_used_as_recovery_target(self):
  with tempfile.TemporaryDirectory() as directory:
   target=Path(directory);row={'filesystems':[{'fstype':'btrfs','uuid':'production','fsroot':'/','options':'rw'}]}
   with patch('subprocess.check_output',return_value=json.dumps(row)):
    with self.assertRaises(IntegrityError):restore_files(Repository(self.files()),B,target,source_filesystem='production')
   self.assertEqual(list(target.iterdir()),[])
 def test_nonempty_target_preserves_existing_content(self):
  with tempfile.TemporaryDirectory() as directory:
   target=Path(directory);(target/'keep').write_text('preserve');row={'filesystems':[{'fstype':'btrfs','uuid':'new-fs','fsroot':'/','options':'rw'}]}
   with patch('subprocess.check_output',return_value=json.dumps(row)):
    with self.assertRaises(IntegrityError):restore_files(Repository(self.files()),B,target,source_filesystem='production')
   self.assertEqual((target/'keep').read_text(),'preserve')
 def test_database_wal_identity_and_gap(self):
  identity={'system':'cluster','timeline':1,'image':'pinned','segment_size':16*1024**2}
  rows={A:{'id':A,'sequence':1,'resource':'database','parent':None,'previous':None,'producer':{**identity,'kind':'postgres-base'},'result':{'end_lsn':128}},B:{'id':B,'sequence':2,'resource':'database','parent':A,'previous':A,'producer':{**identity,'kind':'postgres-wal','start_lsn':128,'end_lsn':256}}}
  self.assertEqual(len(chain(Repository(rows),B,resource='database')),2)
  bad=copy.deepcopy(rows);bad[B]['producer']['start_lsn']=129
  with self.assertRaises(IntegrityError):chain(Repository(bad),B,resource='database')
  bad=copy.deepcopy(rows);bad[B]['producer']['timeline']=2
  with self.assertRaises(IntegrityError):chain(Repository(bad),B,resource='database')
if __name__=='__main__':unittest.main()
