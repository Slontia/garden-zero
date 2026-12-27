"""Local coverage evidence, no source scan or remote requests."""
import sys,tempfile,json,time,unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_backup_coverage as coverage

class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.c={'host':self.temp.name};self.root=Path(self.temp.name)/'state';self.root.mkdir()
  self.account={'id':'fixture','backup':{'state':'success','last_success':'2026-01-03T00:00:00+00:00'}}
  self.point={'state':'ready','created':'2026-01-01T00:00:00+00:00','snapshot_uuid':'snapshot','source_uuid':'source','creation_generation':10}
  self.state={'accounts':{'fixture':{'data_parent':'old','data_pending':{'id':'new','identity':{'snapshot_uuid':'snapshot'}}}},'checkpoints':{'old':self.point,'new':self.point}}
  self.write('native-cloud.json',self.state)
 def write(self,name,value):(self.root/name).write_text(json.dumps(value))
 def test_capture_does_not_use_upload_completion(self):
  rows=coverage.summary(self.c,self.account)['resources'];self.assertEqual(rows[0]['captured_at'],self.point['created']);self.assertIsNone(rows[1]['captured_at']);self.assertEqual(rows[0]['pending_at'],self.point['created'])
 def test_old_missing_metadata_stays_unknown(self):
  self.state['checkpoints']={};self.write('native-cloud.json',self.state)
  self.assertIsNone(coverage.summary(self.c,self.account)['resources'][0]['captured_at'])
 def test_source_identity_and_observation_expiry(self):
  row={'checked_at':time.time(),'state':'ready','source_uuid':'source','generation':11}
  self.write('native-observation.json',row);self.assertEqual(coverage.summary(self.c,self.account)['newer_files'],'yes')
  row['generation']=10;self.write('native-observation.json',row);self.assertEqual(coverage.summary(self.c,self.account)['newer_files'],'not_observed')
  for changes in ({'checked_at':time.time()-100},{'source_uuid':'other'}):
   self.write('native-observation.json',{**row,**changes});self.assertEqual(coverage.summary(self.c,self.account)['newer_files'],'unknown')
 def test_pending_identity_mismatch_and_invalid_time(self):
  self.assertIsNone(coverage.capture_time('data','new',{'snapshot_uuid':'other'},self.state))
  self.assertIsNone(coverage.timestamp('2026-01-01'))
 def test_committed_resource_times_remain_independent(self):
  manifest={'id':'db','producer':{'capture_started_at':'2026-01-02T00:00:00+00:00'},'created_at':'2026-01-03T00:00:00+00:00'}
  evidence=coverage.committed('database',manifest,self.state);self.assertNotEqual(evidence['captured_at'],evidence['committed_at'])
  self.state['accounts']['fixture']['resource_coverage']={'database':evidence};self.write('native-cloud.json',self.state)
  self.assertEqual(coverage.summary(self.c,self.account)['resources'][1]['captured_at'],manifest['producer']['capture_started_at'])
 def test_observation_failure_does_not_report_no_changes(self):
  snapshots=Mock();snapshots.source.side_effect=RuntimeError('offline');coverage.observe(self.c,snapshots)
  self.assertEqual(coverage.summary(self.c,self.account)['newer_files'],'unknown');snapshots.source.assert_called_once_with()

if __name__=='__main__':unittest.main()
