#!/usr/bin/env python3
"""Manager WAL gap/rebase and rollback behavior with encrypted local object fixtures."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import io,copy,tempfile,unittest
from unittest.mock import patch
from nas_native import Manager
from nas_stream import Repository,Journal,Missing,IntegrityError
from nas_pg_stream import Gap
class Store:
 def __init__(self):self.objects={}
 def empty(self):return not self.objects
 def put(self,key,value):self.objects[key]=value
 def get(self,key,limit):
  if key not in self.objects:raise Missing(key)
  return self.objects[key]
class State:
 def __init__(self):self.value={'accounts':{}}
 def snapshot(self):return copy.deepcopy(self.value)
 def account(self,ident,**changes):self.value['accounts'].setdefault(ident,{}).update(changes)
class Base(io.BytesIO):
 def finish(self):return {'end_lsn':200,'timeline':1,'start_lsn':128}
class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);root=Path(self.temp.name);self.repo=Repository(Store(),b'public-manager-database-fixture-password',initialize=True);self.j=Journal(root/'journal.sqlite');self.addCleanup(self.j.close);self.identity={'system':'fixture','timeline':1,'image':'pinned','segment_size':16*1024**2,'flush_lsn':'0/C8'}
  self.old=self.repo.upload('database','a'*32,io.BytesIO(b'previous-base'),self.j,producer={'kind':'postgres-base',**self.identity},finish=lambda:{'end_lsn':100,'timeline':1})
  self.m=Manager.__new__(Manager);self.m.c={'image':str(root/'database.img'),'critical_outer_free':0};self.m.state=State();self.m.guard=lambda:None
  outer=self
  class Client:
   def __init__(self,c):pass
   def identity(self):return outer.identity
   def wal(self,*args,**kwargs):raise Gap('fixture WAL recycled')
   def base(self,*args,**kwargs):return Base(b'fresh-physical-base')
  self.client=Client
 def test_wal_gap_rebuilds_baseline_without_destroying_prior(self):
  with patch('nas_pg_backup.Client',self.client):
   with self.assertRaises(Gap):self.m.database({'id':'target'},self.repo,self.j)
   self.assertTrue(self.m.state.snapshot()['accounts']['target']['database_force_base']);self.assertEqual(self.repo.head('database')['commit'],self.old['id'])
   fresh=self.m.database({'id':'target'},self.repo,self.j)
  self.assertEqual(fresh['producer']['kind'],'postgres-base');self.assertIsNone(fresh['parent']);self.assertEqual(fresh['sequence'],2);result=io.BytesIO();self.repo.restore(self.old['id'],result.write);self.assertEqual(result.getvalue(),b'previous-base')
 def test_migrated_cluster_never_recovers_old_pending_commit(self):
  old_identity={**self.identity,'kind':'postgres-base'}
  self.m.state.account('target',database_pending={'id':self.old['id'],'identity':old_identity,'parent':None})
  self.identity={**self.identity,'system':'new-cluster'}
  with patch('nas_pg_backup.Client',self.client):fresh=self.m.database({'id':'target'},self.repo,self.j)
  self.assertEqual(fresh['producer']['system'],'new-cluster');self.assertIsNone(fresh['parent'])
  self.assertNotEqual(fresh['id'],self.old['id']);self.assertEqual(self.repo.manifest(self.old['id'])['producer']['system'],'fixture')
 def test_unprepared_cluster_fails_before_file_transport(self):
  self.m.reconcile_creations=lambda:None;self.m.collect=lambda:None
  with patch('nas_pg_backup.Client',side_effect=IntegrityError('cluster identity changed')),patch('nas_native.RcloneStore') as transport,patch('nas_cloud_state.update_account'),patch('nas_cloud_state.event'):
   with self.assertRaises(IntegrityError):self.m.backup({'id':'target'})
   transport.assert_not_called()
 def test_source_flush_rollback_refused(self):
  self.identity['flush_lsn']='0/32'
  with patch('nas_pg_backup.Client',self.client):
   with self.assertRaises(IntegrityError):self.m.database({'id':'target'},self.repo,self.j)
  self.assertEqual(self.repo.head('database')['commit'],self.old['id'])
if __name__=='__main__':unittest.main()
