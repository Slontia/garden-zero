"""Isolated orchestration tests. No Docker, identity provider or user data changes."""
import contextlib,json,sys,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_accounts as accounts

class Client:
 def __init__(self):self.created=0;self.disabled=0;self.fail=False
 def ready(self):pass
 def prepare(self):pass
 def create(self,row,persist):
  self.created+=1;row['identity']={'pk':123};persist()
  if self.fail:raise RuntimeError('fixture connection failure')
  row['user_id']=str(uuid.uuid4());persist()
 def mutable(self,row):pass
 def delete(self,row):self.disabled+=1
 def restore(self,row):pass
 def list(self,state):return list(state['accounts'].values())
 def enter(self,*args):return {'entered':True}

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.c={'host':self.tmp.name};(Path(self.tmp.name)/'state').mkdir();self.client=Client();self.key=str(uuid.uuid4())
  self.stack=contextlib.ExitStack();self.stack.enter_context(patch('nas_accounts.adapter',return_value=self.client));self.stack.enter_context(patch('nas_operations.application_lock',side_effect=lambda *a,**k:contextlib.nullcontext()));self.stack.enter_context(patch('nas_state.audit'));self.stack.enter_context(patch('nas_volume.volume'));self.stack.enter_context(patch('nas_volume.verify_mount'))
 def tearDown(self):self.stack.close();self.tmp.cleanup()
 def call(self,op,**values):return accounts.action(self.c,{'app':'immich','operation':op,**values})
 def create(self):return self.call('create',request_id=self.key,name='Private')
 def test_idempotency(self):
  self.create();self.create();self.assertEqual(self.client.created,1)
 def test_durable_failure_and_retry(self):
  self.client.fail=True
  with self.assertRaises(RuntimeError):self.create()
  row=accounts.read(self.c,'immich')['accounts'][self.key];self.assertEqual(row['identity']['pk'],123);self.assertEqual(row['state'],'creating')
  self.client.fail=False;self.call('retry',id=self.key);self.assertEqual(accounts.read(self.c,'immich')['accounts'][self.key]['state'],'ready')
 def test_existing_account_protected(self):
  with self.assertRaises(RuntimeError):self.call('delete',id=str(uuid.uuid4()),confirmed=True)
  self.assertEqual(self.client.disabled,0)
 def test_delete_confirmation_and_restore(self):
  self.create()
  with self.assertRaises(RuntimeError):self.call('delete',id=self.key)
  self.call('delete',id=self.key,confirmed=True);self.assertEqual(self.client.disabled,1)
  self.call('restore',id=self.key);self.assertEqual(accounts.read(self.c,'immich')['accounts'][self.key]['state'],'ready')
 def test_name_and_path_validation(self):
  for name in ('','\n','a'*65):
   with self.assertRaises(RuntimeError):self.call('create',name=name,request_id=self.key)
  with self.assertRaises(RuntimeError):self.call('create',name='ok',request_id='../../x')
  with self.assertRaises(RuntimeError):accounts.action(self.c,{'app':'../x','operation':'list'})
 def test_private_atomic_journal(self):
  self.create();p=accounts.path(self.c,'immich');self.assertEqual(p.stat().st_mode&0o777,0o600);self.assertEqual(len(list(p.parent.glob('.accounts-*'))),0)

if __name__=='__main__':unittest.main()
