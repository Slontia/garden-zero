#!/usr/bin/env python3
"""Orphan cleanup ownership guards and process-death state recovery without Docker writes."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import json,os,tempfile,unittest,subprocess
from unittest.mock import patch
import nas_native_cleanup as cleanup
from nas_backup_control import save,begin
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);root=Path(self.tmp.name)
  for name in ('state','logs'):(root/name).mkdir()
  self.root=root;self.c={'host':str(root),'project':'fixture'};self.task='a'*32
  self.row={'Id':'b'*64,'Name':'/nas-native-'+('c'*32),'Config':{'Labels':{'nas.purpose':cleanup.PURPOSE,'nas.instance':cleanup.instance(self.c),'nas.backup.task':self.task,'nas.owner.pid':'99999999','nas.owner.start':'0'}}}
  save(root/'state/cloud-accounts.json',{'accounts':[]})
 def output(self,args,**kw):return json.dumps([self.row]) if 'inspect' in args else self.row['Id']+'\n'
 def test_only_dead_scoped_worker_removed(self):
  with patch.object(cleanup.subprocess,'check_output',side_effect=self.output),patch.object(cleanup.subprocess,'run',return_value=subprocess.CompletedProcess([],0)) as run:
   self.assertEqual(cleanup.cleanup(self.c,self.task)['removed'],[self.row['Name'][1:]])
  self.assertEqual(run.call_args.args[0][-3:],['rm','-f',self.row['Id']])
 def test_live_owner_never_stopped_or_finalized(self):
  row=begin(self.c,'cloud');self.task=row['id'];save(self.root/'state/cloud-backup.json',{'task':self.task,'state':'running'});self.row['Config']['Labels'].update({'nas.owner.pid':str(os.getpid()),'nas.owner.start':Path('/proc/self/stat').read_text().split()[21],'nas.backup.task':self.task})
  with patch.object(cleanup.subprocess,'check_output',side_effect=self.output),patch.object(cleanup.subprocess,'run') as run:cleanup.cleanup(self.c,self.task)
  run.assert_not_called();self.assertEqual(json.loads((self.root/'state/cloud-backup.json').read_text())['state'],'running')
 def test_other_project_or_compose_container_refused(self):
  for field,value in [('nas.instance','foreign'),('com.docker.compose.project','another-project')]:
   original=dict(self.row['Config']['Labels']);self.row['Config']['Labels'][field]=value
   with patch.object(cleanup.subprocess,'check_output',side_effect=self.output),patch.object(cleanup.subprocess,'run') as run:
    with self.assertRaises(RuntimeError):cleanup.cleanup(self.c,self.task)
   run.assert_not_called();self.row['Config']['Labels']=original
 def test_crashed_account_retains_last_success(self):
  save(self.root/'state/backup-operation.json',{'id':self.task,'state':'running','pid':99999999,'process_start':'0'})
  save(self.root/'state/cloud-accounts.json',{'accounts':[{'id':'target','backup_job':{'task':self.task,'pid':99999999,'process_start':'0'},'backup':{'state':'running','last_success':'prior'}}]})
  cleanup.finalize(self.c,self.task);account=json.loads((self.root/'state/cloud-accounts.json').read_text())['accounts'][0]
  self.assertEqual(account['backup']['state'],'interrupted');self.assertEqual(account['backup']['last_success'],'prior')
if __name__=='__main__':unittest.main()
