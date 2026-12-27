#!/usr/bin/env python3
"""Private lock fixtures and mocked service work; never operate production containers."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import concurrent.futures,json,tempfile,threading,time,unittest
from unittest.mock import patch
import nasctl as n
import nas_apps as apps
import nas_commands, nas_volume, nas_state, nas_operations, nas_lifecycle
class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='nas-app-concurrency-');self.root=Path(self.temp.name);self.patch=patch.object(n,'LOCK_ROOT',self.root/'locks');self.patch.start();self.runtime_patch=patch.object(nas_operations,'runtime_dir',return_value=self.root/'locks');self.runtime_patch.start()
 def tearDown(self):self.runtime_patch.stop();self.patch.stop();self.temp.cleanup()
 def test_independent_applications_enter_at_the_same_time(self):
  barrier=threading.Barrier(2);entered=[]
  def job(name):
   with n.application_lock(name,{'action':'app-power','enabled':True}):
    entered.append(name);barrier.wait(timeout=2)
  with concurrent.futures.ThreadPoolExecutor(2) as pool:list(pool.map(job,['git','joplin']))
  self.assertEqual(set(entered),{'git','joplin'});self.assertFalse(n.application_operations())
 def test_parent_and_its_feature_cannot_overlap(self):
  with n.application_lock('immich',{'action':'app-power','enabled':True}):
   with self.assertRaisesRegex(RuntimeError,'此应用'):
    with n.application_lock('immich',{'action':'app-feature','feature':'intelligence','enabled':True}):pass
 def test_maintenance_excludes_app_operations(self):
  with n.lock():
   with self.assertRaises(RuntimeError):
    with n.application_lock('git',{'action':'app-power','enabled':True}):pass
 def test_model_preparation_allows_accounts_but_excludes_maintenance(self):
  import nas_accounts as accounts
  c={'host':str(self.root)}
  with n.application_lock('immich',{'action':'prepare-model'},shared=True):
   with accounts.account_lock(c,'immich'):
    with self.assertRaises(RuntimeError):
     with accounts.account_lock(c,'immich'):pass
    with self.assertRaises(RuntimeError):
     with n.application_lock('immich',{'action':'app-power'}):pass
    with self.assertRaises(RuntimeError):
     with n.lock():pass
  with n.application_lock('immich',{'action':'apply-model'}):
   with self.assertRaises(RuntimeError):
    with accounts.account_lock(c,'immich'):pass
  with n.lock():pass
 def test_readonly_accounts_remain_available_under_exclusive_app_lock(self):
  import nas_accounts as accounts
  from unittest.mock import Mock
  client=Mock();client.list.return_value=[];c={'host':str(self.root)}
  with patch.object(accounts,'adapter',return_value=client),n.application_lock('immich',{'action':'apply-model'}):
   self.assertEqual(accounts.action(c,{'app':'immich','operation':'list'}),{'accounts':[]})
  self.assertFalse(n.application_operations())
 def test_model_worker_changes_from_shared_to_exclusive_access(self):
  import nas_accounts as accounts,nas_intelligence as intelligence
  from unittest.mock import Mock
  c={'host':str(self.root)};client=Mock();phases=[]
  def prepare(row):
   with accounts.account_lock(c,'immich'):phases.append('prepare')
  def switch(row,update,prepared=False):
   self.assertTrue(prepared)
   with self.assertRaises(RuntimeError):
    with accounts.account_lock(c,'immich'):pass
   phases.append('apply')
  client.prepare.side_effect=prepare;client.switch.side_effect=switch
  row={'model':'fixture','state':'validating'}
  with patch.object(intelligence,'adapter',return_value=client),patch.object(nas_volume,'volume'),patch.object(nas_volume,'verify_mount'),patch.object(nas_state,'audit'):
   intelligence.work(c,'immich',row)
  self.assertEqual(phases,['prepare','apply']);self.assertEqual(row['state'],'submitted')
 def test_running_app_operation_excludes_backup_or_shutdown(self):
  with n.application_lock('git',{'action':'app-power','enabled':True}):
   with self.assertRaises(RuntimeError):
    with n.lock():pass
 def test_bounded_maintenance_wait_acquires_after_reader_exits(self):
  entered=threading.Event()
  def reader():
   with n.lock(shared=True):entered.set();time.sleep(.15)
  worker=threading.Thread(target=reader);worker.start();entered.wait(2)
  try:
   with n.lock(timeout=1):pass
  finally:worker.join()
 def test_bounded_maintenance_wait_times_out(self):
  with n.lock(shared=True):
   started=time.monotonic()
   with self.assertRaises(RuntimeError):
    with n.lock(timeout=.1):pass
   self.assertLess(time.monotonic()-started,1)
 def test_operation_metadata_visible_then_cleared(self):
  with n.application_lock('git',{'action':'app-power','enabled':True}):
   value=n.application_operations()['git'];self.assertTrue(value['enabled']);self.assertIn('started_at',value)
  self.assertFalse(n.application_operations())
 def test_error_releases_locks_and_operation_metadata(self):
  with self.assertRaises(ValueError):
   with n.application_lock('git',{'action':'app-power','enabled':True}):raise ValueError('fixture')
  self.assertFalse(n.application_operations())
  with n.lock():pass
 def test_http_action_dispatch_is_concurrent_between_apps(self):
  barrier=threading.Barrier(2);visited=[]
  def power(c,name,enabled):visited.append(name);barrier.wait(timeout=2)
  with patch.object(apps,'power',side_effect=power),concurrent.futures.ThreadPoolExecutor(2) as pool:
   futures=[pool.submit(n.action,{}, {'action':'app-power','app':name,'enabled':True}) for name in ['git','joplin']]
   for future in futures:future.result(timeout=3)
  self.assertEqual(set(visited),{'git','joplin'})
 def test_concurrent_intent_updates_do_not_overwrite_other_app(self):
  (self.root/'state').mkdir();c={'host':str(self.root),'autostart':['meta']};original=n.desired_state
  def slow_read(config):value=original(config);time.sleep(.03);return value
  barrier=threading.Barrier(2)
  def change(module):barrier.wait(timeout=2);n.remember(c,[module],True)
  with patch.object(nas_state,'desired_state',side_effect=slow_read),concurrent.futures.ThreadPoolExecutor(2) as pool:list(pool.map(change,['git','knowledge']))
  self.assertTrue({'git','knowledge'}<=set(original(c)['modules']))
 def test_feature_preference_does_not_claim_effective_while_starting(self):
  modules={m:{'state':'ready','containers':[{'state':'running','health':'healthy'} for _ in services]} for m,services in n.MODULES.items()}
  modules['ml']['state']='starting'
  feature=apps.snapshot({},modules,{'ml_preference':True})['immich']['features'][0]
  self.assertTrue(feature['enabled']);self.assertTrue(feature['active']);self.assertFalse(feature['effective'])
  modules['ml']['state']='ready';self.assertTrue(apps.snapshot({},modules,{'ml_preference':True})['immich']['features'][0]['effective'])
 def test_stopped_parent_means_feature_is_not_effective(self):
  modules={m:{'state':'stopped','containers':[]} for m in n.MODULES}
  feature=apps.snapshot({},modules,{'ml_preference':True})['immich']['features'][0]
  self.assertTrue(feature['enabled']);self.assertFalse(feature['effective'])
if __name__=='__main__':unittest.main(verbosity=2)
