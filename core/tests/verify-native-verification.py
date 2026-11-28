#!/usr/bin/env python3
"""Native verification concurrency and read-only diagnostics, entirely mocked remote."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import tempfile,unittest
from unittest.mock import patch,MagicMock
import nas_cloud as cloud
class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  for name in ('state','secrets','logs'):(self.root/name).mkdir()
  (self.root/'secrets/backup-password').write_bytes(b'public-test-password-material-32bytes')
  self.c={'host':str(self.root),'cloud_backup_engine':'btrfs-v1'};self.a={'id':'fixture','state':'verifying','mount':'/fixture','remote_path':'backup','repository_owned':True,'native_repository':{'id':'a'*32,'state':'ready'},'backup':{'last_error':'previous failure'}}
  cloud.save(self.root/'state/cloud-accounts.json',{'accounts':[self.a]})
 def test_slow_remote_check_does_not_lock_accounts_or_lose_updates(self):
  def head(resource):
   with cloud.account_lock(self.c):pass
   cloud.update_account(self.c,'fixture',auto_backup=False)
   if resource=='data':
    with cloud.account_lock(self.c):
     value=cloud.metadata(self.c);value['accounts'].append({'id':'added-during-verification','state':'authorized'});cloud.save(self.root/'state/cloud-accounts.json',value)
  repo=MagicMock();repo.head.side_effect=head
  with patch('nas_objects.RcloneStore'),patch('nas_stream.Repository',return_value=repo):cloud.verify_native(self.c,'fixture',diagnostic=True)
  items=cloud.metadata(self.c)['accounts'];self.assertEqual(len(items),2);self.assertFalse(items[0]['auto_backup']);self.assertEqual(items[0]['backup']['last_error'],'previous failure');self.assertEqual(items[0]['state'],'ready');repo.put.assert_not_called()
 def test_requested_diagnosis_waits_for_other_account_transfer(self):
  self.a.update(state='ready',diagnosis_required=True,next_verify_after=0);cloud.save(self.root/'state/cloud-accounts.json',{'accounts':[self.a]})
  with patch('nas_backup_control.status',return_value={'operation':{'kind':'cloud','state':'running'}}),patch.object(cloud,'start_verification') as start:
   cloud.maintain_accounts(self.c);start.assert_not_called()
  with patch('nas_backup_control.status',return_value={'operation':{'kind':'cloud','state':'success'}}),patch.object(cloud,'start_verification') as start:
   cloud.maintain_accounts(self.c);start.assert_called_once_with(self.c,'fixture',diagnostic=True)
 def test_diagnostic_failure_is_persisted_without_initialization(self):
  with patch('nas_objects.RcloneStore'),patch('nas_stream.Repository',side_effect=RuntimeError('fixture ownership mismatch')) as constructor:
   with self.assertRaises(RuntimeError):cloud.verify_native(self.c,'fixture',diagnostic=True)
  self.assertFalse(constructor.call_args.kwargs['initialize']);self.assertEqual(cloud.metadata(self.c)['accounts'][0]['state'],'failed')
 def test_unknown_nonempty_destination_never_configures_or_uploads(self):
  self.a.pop('repository_owned');self.a.pop('native_repository');cloud.save(self.root/'state/cloud-accounts.json',{'accounts':[self.a]})
  with patch.object(cloud,'remote_listing',side_effect=[[{'name':'backup','is_dir':True}],[{'name':'foreign.txt'}]]),patch.object(cloud,'configure_transport') as configure,patch('nas_objects.RcloneStore') as store:
   with self.assertRaises(RuntimeError):cloud.verify_native(self.c,'fixture')
  configure.assert_not_called();store.assert_not_called()
if __name__=='__main__':unittest.main()
