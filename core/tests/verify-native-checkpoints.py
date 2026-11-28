#!/usr/bin/env python3
"""Crash reconciliation only adopts clones matching durable source/generation intent."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import copy,unittest
from unittest.mock import Mock,patch
from nas_native import Manager
from nas_stream import IntegrityError
class State:
 def __init__(self,value):self.value=copy.deepcopy(value)
 def snapshot(self):return copy.deepcopy(self.value)
 def update(self,fn):fn(self.value)
 def checkpoint(self,ident,**fields):self.value['checkpoints'][ident].update(fields)
class Tests(unittest.TestCase):
 def manager(self):
  m=Manager.__new__(Manager);m.snapshots=Mock();m.snapshots.source.return_value={'uuid':'active','generation':20};m.snapshots.path.return_value.exists.return_value=True;m.snapshots.metadata.return_value={'snapshot_uuid':'immutable','source_uuid':'active','creation_generation':11};m.state=State({'checkpoints':{'a'*32:{'state':'creating','source_uuid':'active','requested_generation':10}}});return m
 def test_registered_create_can_resume_after_missing_uuid_write(self):
  m=self.manager();m.reconcile_creations();record=m.state.value['checkpoints']['a'*32];self.assertEqual(record['state'],'ready');self.assertEqual(record['snapshot_uuid'],'immutable');m.snapshots.discard.assert_not_called()
 def test_foreign_source_or_generation_refused(self):
  for value in [{'source_uuid':'foreign','creation_generation':11},{'source_uuid':'active','creation_generation':10}]:
   m=self.manager();m.snapshots.metadata.return_value.update(value)
   with self.assertRaises(IntegrityError):m.reconcile_creations()
   self.assertEqual(m.state.value['checkpoints']['a'*32]['state'],'creating');m.snapshots.discard.assert_not_called()
 def test_missing_clone_only_discards_empty_registration(self):
  m=self.manager();m.snapshots.path.return_value.exists.return_value=False;m.reconcile_creations();self.assertEqual(m.state.value['checkpoints'],{});m.snapshots.discard.assert_not_called()
 def test_deleted_account_releases_clone_but_keeps_recovery_cursor(self):
  m=self.manager();m.c={'host':'/fixture'};m.state.value={'latest':None,'checkpoints':{'a'*32:{'state':'ready','snapshot_uuid':'immutable'}},'accounts':{'deleted':{'data_parent':'a'*32,'data_pending':{'id':'b'*32,'identity':{'proof':'retained'}}}}}
  with patch('nas_cloud.metadata',return_value={'accounts':[]}):m.collect()
  m.snapshots.discard.assert_called_once_with('a'*32,'immutable');self.assertIn('deleted',m.state.value['accounts']);self.assertEqual(m.state.value['checkpoints'],{})
 def test_unknown_creation_intent_never_adopted(self):
  m=self.manager();m.state.value['checkpoints']['a'*32].pop('requested_generation')
  with self.assertRaises(IntegrityError):m.reconcile_creations()
if __name__=='__main__':unittest.main()
