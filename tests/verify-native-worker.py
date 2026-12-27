#!/usr/bin/env python3
"""Actual worker orchestration with isolated locks, accounts and producer adapter."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import importlib.util,tempfile,unittest,contextlib,fcntl
from unittest.mock import patch
import nas_cloud as cloud
from nas_backup_control import begin,cancel,status,Interrupted
module_spec=importlib.util.spec_from_file_location('native_worker_fixture',Path(__file__).resolve().parents[1]/'lib/native-backup-worker.py');worker=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(worker)
class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  for name in ('state','logs'):(self.root/name).mkdir()
  self.c={'host':str(self.root)};cloud.save(self.root/'state/cloud-accounts.json',{'accounts':[{'id':name,'state':'ready','backup':{'state':'running','last_success':'prior'}} for name in ('first','second')]})
  self.row=begin(self.c,'cloud');self.spec={'id':self.row['id'],'accounts':['first','second']};self.specfile=self.root/'state/spec.json';self.specfile.write_text('fixture');self.visited=[]
 @contextlib.contextmanager
 def lifecycle(self,shared=False,*,c=None):
  with (self.root/'lifecycle.lock').open('a') as stream:
   fcntl.flock(stream,fcntl.LOCK_SH if shared else fcntl.LOCK_EX);yield
 def run_job(self,backup):
  manager=type('Manager',(),{'backup':staticmethod(backup)})()
  with patch.object(worker,'lock',side_effect=self.lifecycle):worker.run_job(self.c,self.spec,self.row,specfile=self.specfile,manager_factory=lambda c:manager)
 def success(self,account):
  self.visited.append(account['id']);cloud.update_account(self.c,account['id'],backup={'state':'success','last_success':'new'})
 def test_target_failure_does_not_prevent_other_target(self):
  def backup(account):
   if account['id']=='first':cloud.update_account(self.c,'first',backup={'state':'failed'});raise RuntimeError('fixture first failure')
   self.success(account)
  with self.assertRaises(RuntimeError):self.run_job(backup)
  self.assertEqual(self.visited,['second']);self.assertEqual(status(self.c)['operation']['state'],'failed');self.assertFalse(self.specfile.exists())
 def test_cancel_stops_next_target_preserves_previous_success(self):
  def backup(account):self.success(account);cancel(self.c,self.row['id'])
  with self.assertRaises(Interrupted):self.run_job(backup)
  self.assertEqual(self.visited,['first']);accounts=cloud.metadata(self.c)['accounts'];self.assertEqual(accounts[0]['backup']['state'],'success');self.assertEqual(accounts[1]['backup']['state'],'interrupted');self.assertEqual(status(self.c)['operation']['state'],'interrupted')
 def test_cancellation_does_not_become_warning_or_erase_real_failure(self):
  from nas_backup_control import failed_record
  empty=failed_record({'last_success':'prior'},Interrupted('cancelled'))
  self.assertEqual(empty['state'],'interrupted');self.assertNotIn('last_error',empty)
  prior=failed_record({'last_error':'network failure','last_error_at':'earlier'},Interrupted('cancelled'))
  self.assertEqual(prior['last_error'],'network failure');self.assertEqual(prior['last_error_at'],'earlier')
  def backup(account):cancel(self.c,self.row['id']);raise Interrupted('cancelled')
  with self.assertRaises(Interrupted):self.run_job(backup)
  self.assertTrue(all(not a['backup'].get('last_error') for a in cloud.metadata(self.c)['accounts']))
 def test_backup_holds_shared_lifecycle_but_excludes_shutdown(self):
  def backup(account):
   with (self.root/'lifecycle.lock').open('a') as application:
    fcntl.flock(application,fcntl.LOCK_SH|fcntl.LOCK_NB)
    with (self.root/'lifecycle.lock').open('a') as shutdown:
     with self.assertRaises(BlockingIOError):fcntl.flock(shutdown,fcntl.LOCK_EX|fcntl.LOCK_NB)
   self.success(account)
  self.run_job(backup);self.assertEqual(status(self.c)['operation']['state'],'success')
 def test_manager_initialization_failure_clears_running_account_states(self):
  with patch.object(worker,'lock',side_effect=self.lifecycle):
   with self.assertRaises(RuntimeError):worker.run_job(self.c,self.spec,self.row,specfile=self.specfile,manager_factory=lambda c:(_ for _ in ()).throw(RuntimeError('fixture offline')))
  self.assertTrue(all(a['backup']['state']=='failed' for a in cloud.metadata(self.c)['accounts']));self.assertFalse(self.specfile.exists())
if __name__=='__main__':unittest.main()
