#!/usr/bin/env python3
"""Telemetry fixtures only; no source scan, Docker or cloud traffic."""
import sys,tempfile,json,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
from nas_backup_progress import Progress,current,enrich,baseline_size,activity,_RATES,_ESTIMATES,_ACTIVITY
from unittest.mock import patch
from types import SimpleNamespace
import subprocess
from nas_backup_control import ACTIVE
class Tests(unittest.TestCase):
 def setUp(self):
  _RATES.clear();_ESTIMATES.clear();_ACTIVITY.clear()
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.c={'host':self.temp.name};(Path(self.temp.name)/'state').mkdir();self.account={'id':'fixture','backup_job':{'task':'task'}}
  self.token=ACTIVE.set(type('Control',(),{'row':{'id':'task'}})());self.addCleanup(ACTIVE.reset,self.token)
 def test_partial_stats_are_deduplicated_and_retry_bytes_counted(self):
  p=Progress(self.c,'fixture');sample=p.transfer('uploaded');raw=json.dumps({'stats':{'bytes':100,'speed':10}}).encode()
  sample(raw);sample(raw);p.transfer('uploaded')(raw);p.update(force=True)
  row=current(self.c,self.account);self.assertEqual(row['uploaded_bytes'],200);self.assertEqual(row['uploaded_speed'],10);self.assertIsNone(row['total_bytes'])
 def test_task_binding_and_stale_progress(self):
  p=Progress(self.c,'fixture');p.update(force=True,updated_at=time.time()-20)
  row=current(self.c,self.account);self.assertFalse(row['stale'])
  path=p.path;row['updated_at']=time.time()-20;path.write_text(json.dumps(row));self.assertTrue(current(self.c,self.account)['stale'])
  self.account['backup_job']['task']='new';self.assertIsNone(current(self.c,self.account))
 def test_invalid_or_unrelated_log_records_are_ignored(self):
  p=Progress(self.c,'fixture');sample=p.transfer('downloaded')
  for raw in (b'broken',b'{"msg":"secret diagnostic"}',b'{"stats":{"bytes":-1}}',b'{"stats":{"bytes":NaN}}'):sample(raw)
  p.update(force=True);self.assertEqual(current(self.c,self.account)['downloaded_bytes'],0)
 def test_running_child_reports_stats_before_exit(self):
  from nas_backup_control import run
  control=type('Control',(),{'suspended':False,'check':lambda self:None})();token=ACTIVE.set(control)
  samples=[]
  try:
   result=run([sys.executable,'-c','import sys,time;sys.stderr.write("progress\\n");sys.stderr.flush();time.sleep(.6)'],capture_output=True,on_progress=lambda raw:samples.append(raw))
  finally:ACTIVE.reset(token)
  self.assertEqual(result.returncode,0);self.assertGreaterEqual(len(samples),2);self.assertIn(b'progress',samples[0])
 def test_remaining_and_eta_use_verified_throughput_not_replayed_prefix(self):
  row={'task':'task','resource':'data','verified_bytes':100,'resumed_bytes':0,'total_bytes':None,'stale':False}
  with patch('nas_backup_progress.baseline_size',return_value=1000),patch('nas_backup_progress.time.monotonic',return_value=0):enrich(self.c,self.account,row)
  self.assertEqual(row['remaining_bytes'],900);self.assertNotIn('eta_seconds',row)
  row['verified_bytes']=200
  with patch('nas_backup_progress.baseline_size',return_value=1000),patch('nas_backup_progress.time.monotonic',return_value=40):enrich(self.c,self.account,row)
  self.assertEqual(row['eta_seconds'],320);self.assertTrue(row['total_is_estimate'])
  row={'task':'task','resource':'data','verified_bytes':300,'resumed_bytes':200,'total_bytes':None,'stale':False}
  with patch('nas_backup_progress.baseline_size',return_value=1000),patch('nas_backup_progress.time.monotonic',return_value=45):enrich(self.c,self.account,row)
  self.assertNotIn('eta_seconds',row)
 def test_recent_rates_waiting_stale_and_task_reset(self):
  def sample(at,count,**extra):
   row={'task':'task','updated_at':at,'uploaded_bytes':count,'downloaded_bytes':0,'stale':False,**extra}
   with patch('nas_backup_progress.time.time',return_value=at):activity(self.c,self.account,row)
   return row
  first=sample(100,20);self.assertIsNone(first['uploaded_recent_speed']);self.assertIsNone(first['last_progress_at'])
  moved=sample(103,50);self.assertEqual(moved['uploaded_recent_speed'],10);self.assertEqual(moved['last_progress_at'],103);self.assertEqual(moved['activity'],'progressing')
  heartbeat=sample(106,50);self.assertEqual(heartbeat['last_progress_at'],103)
  sample(130,50);waiting=sample(136,50);self.assertEqual(waiting['activity'],'waiting');self.assertEqual(waiting['uploaded_recent_speed'],0)
  stale=sample(150,60,stale=True);self.assertIsNone(stale['uploaded_recent_speed']);self.assertEqual(stale['activity'],'stale');self.assertEqual(stale['last_progress_at'],103)
  reset=sample(153,10,task='new');self.assertIsNone(reset['uploaded_recent_speed']);self.assertIsNone(reset['last_progress_at'])
 def test_worker_progress_timestamp_changes_only_on_advancement(self):
  p=Progress(self.c,'fixture')
  with patch('nas_backup_progress.time.time',return_value=100):p.update(force=True,verified_bytes=20)
  with patch('nas_backup_progress.time.time',return_value=120):p.update(force=True,verified_bytes=20)
  self.assertEqual(p.row['last_progress_at'],100);self.assertEqual(p.row['updated_at'],120)
  with patch('nas_backup_progress.time.time',return_value=130):p.update(force=True,verified_bytes=0,resource='database')
  self.assertEqual(p.row['last_progress_at'],100)
  with patch('nas_backup_progress.time.time',return_value=140):p.transfer('downloaded')(b'{"stats":{"bytes":10}}')
  self.assertEqual(p.row['last_progress_at'],140)
 def test_activity_isolated_by_instance_and_persisted_timestamp(self):
  row={'task':'task','updated_at':100,'uploaded_bytes':20,'stale':False,'last_progress_at':90}
  with patch('nas_backup_progress.time.time',return_value=100):activity(self.c,self.account,row)
  self.assertEqual(row['last_progress_at'],90)
  other={'task':'task','updated_at':103,'uploaded_bytes':50,'stale':False}
  with patch('nas_backup_progress.time.time',return_value=103):activity({'host':'other'},self.account,other)
  self.assertIsNone(other['last_progress_at']);self.assertIsNone(other['uploaded_recent_speed'])
 def test_increment_does_not_use_full_snapshot_size(self):
  state={'accounts':{'fixture':{'data_pending':{'id':'a'*32,'parent':'b'*32}}}}
  (Path(self.c['host'])/'state/native-cloud.json').write_text(json.dumps(state))
  with patch('nas_backup_progress.subprocess.run') as command:
   self.assertIsNone(baseline_size(self.c,self.account,{'resource':'data'}));command.assert_not_called()
 def test_estimate_reads_owned_readonly_snapshot_accounting_and_caches(self):
  state={'accounts':{'fixture':{'data_pending':{'id':'a'*32,'parent':None,'identity':{'snapshot_uuid':'owned'}}}}}
  (Path(self.c['host'])/'state/native-cloud.json').write_text(json.dumps(state));self.c['data_storage']={'mount':'/fixture'}
  info=subprocess.CompletedProcess([],0,'UUID: owned\nFlags: readonly\nSubvolume ID: 264\n','')
  groups=subprocess.CompletedProcess([],0,'0/264 1000 32\n','')
  with patch('nas_storage.verify'),patch.object(Path,'stat',return_value=SimpleNamespace(st_size=64,st_ino=256)),patch.object(Path,'is_symlink',return_value=False),patch('nas_backup_progress.subprocess.run',side_effect=[info,groups]) as command:
   self.assertEqual(baseline_size(self.c,self.account,{'resource':'data'}),1000)
   self.assertEqual(baseline_size(self.c,self.account,{'resource':'data'}),1000);self.assertEqual(command.call_count,2)
 def test_unavailable_storage_only_hides_estimate_and_is_rate_limited(self):
  state={'accounts':{'fixture':{'data_pending':{'id':'a'*32,'parent':None,'identity':{'snapshot_uuid':'owned'}}}}}
  (Path(self.c['host'])/'state/native-cloud.json').write_text(json.dumps(state))
  with patch('nas_storage.verify',side_effect=RuntimeError('offline')) as verify,patch('nas_backup_progress.subprocess.run') as command:
   self.assertIsNone(baseline_size(self.c,self.account,{'resource':'data'}));self.assertIsNone(baseline_size(self.c,self.account,{'resource':'data'}));self.assertEqual(verify.call_count,1);command.assert_not_called()
if __name__=='__main__':unittest.main()
