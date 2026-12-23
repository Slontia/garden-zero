#!/usr/bin/env python3
"""Isolated storage grouping and bounded database-size sampling."""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_storage_metrics as m
class Tests(unittest.TestCase):
 def setUp(self):
  self.c={'data':'/data','host':'/runtime','mount':'/db','project':'fixture'}
  self.disks={key:{'total':100,'used':30,'free':70} for key in ('ssd','backup','database')}
 def test_shared_filesystem_uses_backing_capacity_not_virtual_sum(self):
  self.disks['backup']={'total':50,'used':40,'free':10,'accounting':'host_backing_volume'}
  with patch.object(m,'filesystem',side_effect=['external','linux','linux']):rows=m.groups(self.c,self.disks)
  self.assertEqual(len(rows),2);self.assertEqual(rows[1]['roles'],['runtime','database']);self.assertEqual(rows[1]['capacity']['total'],50)
 def test_separate_filesystems_with_equal_capacity_stay_separate(self):
  with patch.object(m,'filesystem',side_effect=['a','b','c']):self.assertEqual(len(m.groups(self.c,self.disks)),3)
 def test_all_shared_appears_once(self):
  with patch.object(m,'filesystem',return_value='same'):self.assertEqual(m.groups(self.c,self.disks)[0]['roles'],['data','runtime','database'])
 def test_missing_storage_is_not_merged_or_reported_as_zero(self):
  self.disks['ssd']={'state':'unavailable'}
  with patch.object(m,'filesystem',return_value='same'):rows=m.groups(self.c,self.disks)
  self.assertEqual(len(rows),2);self.assertNotIn('total',rows[0]['capacity'])
 def test_stopped_database_does_not_run_sql(self):
  with patch.object(m.subprocess,'check_output') as query:self.assertEqual(m.database_usage(self.c,[]),{'state':'unavailable'});query.assert_not_called()
 def test_database_size_query_cached_and_bounded(self):
  m._DB_CACHE.clear();containers=[{'Config':{'Labels':{'com.docker.compose.service':'database'}},'State':{'Status':'running','Health':{'Status':'healthy'}}}]
  with patch('nas_runtime.docker',return_value=['docker']),patch.object(m.subprocess,'check_output',return_value='123\n') as query:
   self.assertEqual(m.database_usage(self.c,containers)['bytes'],123);m.database_usage(self.c,containers);query.assert_called_once();self.assertEqual(query.call_args.kwargs['timeout'],4)
if __name__=='__main__':unittest.main()
