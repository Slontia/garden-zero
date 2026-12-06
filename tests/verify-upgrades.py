#!/usr/bin/env python3
"""Upgrade planning, immutable commit and failure isolation; fixtures only."""
import sys
sys.dont_write_bytecode=True
import contextlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_updates as u
import nasctl as n
import nas_runtime

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  for name in ('config','state','templates'):(self.root/name).mkdir()
  self.c={'host':str(self.root),'root':str(self.root),'project':'fixture'}
  self.app='joplin';self.key='JOPLIN_IMAGE';self.repo='joplin/server';self.old={'source':self.repo+':3.7.3','image':self.repo+'@sha256:'+'a'*64,'id':'sha256:'+'a'*64,'architecture':'amd64'}
  self.new={'source':self.repo+':3.7.4','image':self.repo+'@sha256:'+'b'*64,'id':'sha256:'+'b'*64,'architecture':'amd64'}
  (self.root/'config/versions.json').write_text(json.dumps({self.key:self.old,'OTHER':{'image':'unchanged'}}))
  (self.root/'templates/versions.lock.json').write_text(json.dumps({self.key:self.old}))
  (self.root/'config/compose.env').write_text('JOPLIN_IMAGE='+self.old['image']+'\nPRIVATE_VALUE=unchanged\n')
  (self.root/'config/nas.yml').write_text('fixture')
 def plan(self):return {'target':'3.7.4','before':{self.key:self.old},'fingerprint':u.fingerprint({self.key:self.old}),'images':{self.key:self.new},'release_url':'https://example.invalid/releases'}
 def row(self):return {'app':self.app,'id':'test','state':'applying','plan':self.plan()}
 @contextlib.contextmanager
 def runtime(self,running=True,fail=False):
  commands=[]
  def command(c,args,timeout=900):
   commands.append(args)
   if args[:2]==['image','inspect']:return json.dumps([{'Architecture':'amd64','Id':self.new['id']}])
   if 'up' in args and fail:raise RuntimeError('fixture readiness failure')
   return ''
  with patch.object(n,'lock',return_value=contextlib.nullcontext()),patch.object(n,'volume'),patch.object(n,'verify_mount'),patch.object(nas_runtime,'verify_daemon'),patch.object(n,'inventory',return_value=[{'service':'joplin','state':'running','health':'healthy'},{'service':'database','state':'running','health':'healthy'}] if running else []),patch.object(n,'wait_services') as wait,patch.object(u,'command',side_effect=command):yield commands,wait
 def test_semver_and_unregistered_apps_rejected(self):
  for value in ('latest','3.7.4;id','3.7','3.7.4-rc1','../../'):
   with self.assertRaises(RuntimeError):u.version(value)
  for name in ('platform','git','../immich',None):
   with self.assertRaises(RuntimeError):u.capability(name)
 def test_no_downgrade_or_major_change_before_docker(self):
  with patch.object(u,'command') as command:
   for target in ('3.7.3','3.7.2','4.0.0'):
    with self.assertRaises(RuntimeError):u.prepare(self.c,self.app,target)
   command.assert_not_called()
 def test_prepare_pins_digest_and_architecture(self):
  def command(c,args,timeout=900):
   return '' if args[0]=='pull' else json.dumps([{'Architecture':'amd64','RepoDigests':[self.new['image']]}])
  with patch.object(u,'command',side_effect=command):
   plan=u.prepare(self.c,self.app,'v3.7.4');self.assertEqual(plan['images'][self.key],self.new)
  with patch.object(u,'command',return_value=json.dumps([{'Architecture':'arm64'}])):
   with self.assertRaisesRegex(RuntimeError,'架构'):u.prepare(self.c,self.app,'3.7.4')
 def test_approval_and_plan_id_are_required(self):
  u.save(self.c,self.app,{'id':'plan','state':'ready','plan':self.plan()})
  for args in ({},{'confirmed':True},{'confirmed':True,'backup_confirmed':True,'plan_id':'wrong'}):
   with self.assertRaises(RuntimeError):u.action(self.c,{'app':self.app,'operation':'apply',**args},False)
 def test_only_running_target_recreated_and_unrelated_config_preserved(self):
  with self.runtime() as (commands,wait):row=u.apply(self.c,self.app,self.row())
  self.assertEqual(row['state'],'succeeded');self.assertFalse(row['committing'])
  up=next(cmd for cmd in commands if 'up' in cmd);self.assertEqual(up[-1],'joplin');self.assertIn('--no-deps',up);self.assertNotIn('database',up)
  self.assertIn('PRIVATE_VALUE=unchanged',(self.root/'config/compose.env').read_text())
  self.assertEqual(u.effective_locks(self.c)[self.key],self.new);wait.assert_called_once()
 def test_disabled_application_stays_disabled(self):
  with self.runtime(False) as (commands,wait):u.apply(self.c,self.app,self.row())
  self.assertFalse(any('up' in cmd for cmd in commands));wait.assert_not_called()
 def test_failed_migration_keeps_new_version_and_blocks_restart(self):
  row=self.row()
  with self.runtime(fail=True):
   with self.assertRaises(RuntimeError):u.apply(self.c,self.app,row)
  self.assertEqual(u.overrides(self.c)[self.key],self.new)
  with self.assertRaises(RuntimeError):u.ensure_start(self.c,['joplin'])
  u.ensure_start(self.c,['immich-server'])
  self.assertIn('originals',u.state(self.c,self.app))
 def test_stale_plan_does_not_mutate_configuration(self):
  row=self.row();row['plan']['fingerprint']='stale';before=(self.root/'config/compose.env').read_bytes()
  with self.runtime(),self.assertRaisesRegex(RuntimeError,'版本已改变'):u.apply(self.c,self.app,row)
  self.assertEqual((self.root/'config/compose.env').read_bytes(),before);self.assertFalse((self.root/'config/image-overrides.json').exists())
 def test_interrupted_commit_and_private_fields(self):
  row=self.row();row.update(pid=999999999,process_start='0',committing=True,originals={'secret':'never-return'})
  u.save(self.c,self.app,row);result=u.action(self.c,{'app':self.app,'operation':'status'})
  self.assertEqual(result['upgrade']['state'],'interrupted');self.assertNotIn('never-return',json.dumps(result))
  with self.assertRaises(RuntimeError):u.action(self.c,{'app':self.app,'operation':'check'})
 def test_override_cannot_change_database_or_repository(self):
  path=self.root/'config/image-overrides.json'
  for overrides in ({'POSTGRES_IMAGE':self.new},{self.key:{**self.new,'image':'evil/image@sha256:'+'b'*64}}):
   path.write_text(json.dumps(overrides))
   with self.assertRaises(RuntimeError):u.effective_locks(self.c)

if __name__=='__main__':unittest.main()
