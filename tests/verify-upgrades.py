#!/usr/bin/env python3
"""Upgrade planning, immutable commit and failure isolation; fixtures only."""
import sys
sys.dont_write_bytecode=True
import contextlib,errno,json,os,socket,ssl,tempfile,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_updates as u
import nasctl as n
import nas_runtime

import nas_commands, nas_volume, nas_state, nas_operations, nas_lifecycle
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  for name in ('config','state','templates'):(self.root/name).mkdir()
  self.c={'host':str(self.root),'root':str(self.root),'project':'fixture'}
  from types import SimpleNamespace
  capacity=patch.object(u.shutil,'disk_usage',return_value=SimpleNamespace(free=32*1024**3))
  capacity.start();self.addCleanup(capacity.stop)
  self.app='joplin';self.key='JOPLIN_IMAGE';self.repo='joplin/server';self.old={'source':self.repo+':3.7.3','image':self.repo+'@sha256:'+'a'*64,'id':'sha256:'+'a'*64,'architecture':'amd64'}
  self.new={'source':self.repo+':3.7.4','image':self.repo+'@sha256:'+'b'*64,'id':'sha256:'+'b'*64,'architecture':'amd64'}
  (self.root/'config/versions.json').write_text(json.dumps({self.key:self.old,'OTHER':{'image':'unchanged'}}))
  (self.root/'templates/versions.lock.json').write_text(json.dumps({self.key:self.old}))
  (self.root/'config/compose.env').write_text('JOPLIN_IMAGE='+self.old['image']+'\nPRIVATE_VALUE=unchanged\n')
  (self.root/'config/nas.yml').write_text('fixture')
 def test_saved_instance_proxy_overrides_environment_and_empty_disables_it(self):
  (self.root/'config/compose.env').write_text('NAS_HTTP_PROXY=\nNAS_HTTPS_PROXY=http://user:private@proxy.test:8080\n')
  with patch.object(u.urllib.request,'getproxies',return_value={'http':'http://shell.test','https':'http://shell.test'}):
   self.assertEqual(u.lookup_proxies(self.c),{'https':'http://user:private@proxy.test:8080'})
 def test_missing_saved_proxy_uses_process_environment(self):
  with patch.object(u.urllib.request,'getproxies',return_value={'https':'http://shell.test'}):
   self.assertEqual(u.lookup_proxies(self.c),{'https':'http://shell.test'})
 def test_fetch_uses_saved_proxy_and_preserves_environment(self):
  from unittest.mock import MagicMock
  opener=MagicMock();response=opener.open.return_value.__enter__.return_value;response.read.return_value=b'{"results":[]}'
  original=dict(os.environ)
  with patch.object(u,'lookup_proxies',return_value={'https':'http://proxy.test:8080'}),patch.object(u.urllib.request,'ProxyHandler') as handler,patch.object(u.urllib.request,'build_opener',return_value=opener):
   self.assertEqual(u.fetch(self.c,'https://hub.example.test/tags'),{'results':[]})
   handler.assert_called_once_with({'https':'http://proxy.test:8080'})
   self.assertEqual(opener.open.call_args.kwargs['timeout'],25)
  self.assertEqual(dict(os.environ),original)
 def test_network_failures_are_actionable_and_do_not_leak_credentials(self):
  cases=[(OSError(errno.ENETUNREACH,'http://user:private@proxy.test/?token=private'),'unreachable'),(TimeoutError('private'),'timeout'),(socket.gaierror(-2,'private'),'dns'),(ssl.SSLCertVerificationError(1,'private'),'certificate'),(OSError(errno.ECONNREFUSED,'private'),'refused')]
  for reason,category in cases:
   with self.subTest(category=category):
    error=u.lookup_error('https://hub.example.test/tags?token=private',urllib.error.URLError(reason),True)
    self.assertEqual(error.diagnostic['category'],category)
    self.assertEqual(error.diagnostic['host'],'hub.example.test')
    self.assertNotIn('private',str(error)+json.dumps(error.diagnostic))
  http_error=urllib.error.HTTPError('https://private',429,'private',{},None)
  error=u.lookup_error('https://hub.example.test/tags',http_error,False);http_error.close()
  self.assertEqual(error.diagnostic['http_status'],429);self.assertIn('429',str(error))
 def test_fetch_converts_urllib_failure_and_worker_records_safe_diagnostic(self):
  from unittest.mock import MagicMock
  opener=MagicMock();opener.open.side_effect=urllib.error.URLError(OSError(errno.ENETUNREACH,'credential-private'))
  with patch.object(u,'lookup_proxies',return_value={}),patch.object(u.urllib.request,'build_opener',return_value=opener):
   with self.assertRaises(u.VersionLookupError) as caught:u.fetch(self.c,'https://hub.example.test/tags?token=credential-private')
  row={'id':'network-failure','app':self.app}
  with patch.object(u,'candidate',side_effect=caught.exception),self.assertLogs('nas_updates',level='ERROR') as logs:
   u.work(self.c,self.app,row,'check',None)
  self.assertEqual(row['state'],'failed');self.assertIn('网络不可达',row['error'])
  self.assertEqual(u.state(self.c,self.app)['diagnostic']['errno'],errno.ENETUNREACH)
  self.assertNotIn('diagnostic',u.public(row))
  self.assertNotIn('credential-private',str(logs.output)+json.dumps(row))
  self.assertIn('network-failure',str(logs.output))

 def test_current_release_is_success_without_image_pull(self):
  row={'id':'current','app':self.app}
  with patch.object(u,'candidate',return_value='v3.7.3'),patch.object(u,'command',side_effect=AssertionError('must not pull')):
   u.work(self.c,self.app,row,'check',None)
  self.assertEqual(row['state'],'current');self.assertEqual(u.public(row)['latest'],'3.7.3')
 def test_blocked_new_release_keeps_latest_version(self):
  row={'id':'blocked','app':self.app}
  with patch.object(u,'candidate',return_value='4.0.0'):
   u.work(self.c,self.app,row,'check',None)
  self.assertEqual(row['state'],'failed');self.assertEqual(u.public(row)['latest'],'4.0.0')
  self.assertIn('跨主版本',row['error'])
 def plan(self):return {'target':'3.7.4','before':{self.key:self.old},'fingerprint':u.fingerprint({self.key:self.old}),'images':{self.key:self.new},'release_url':'https://example.invalid/releases'}
 def row(self):return {'app':self.app,'id':'test','state':'applying','plan':self.plan()}
 def test_apply_does_not_commit_on_maintenance_timeout(self):
  row=self.row()
  with patch('nas_maintenance.maintenance',side_effect=RuntimeError('busy')):
   with self.assertRaisesRegex(RuntimeError,'busy'):u.apply(self.c,self.app,row)
  self.assertFalse(row.get('committing'));self.assertNotIn('backup',row)
 @contextlib.contextmanager
 def runtime(self,running=True,fail=False):
  commands=[]
  def command(c,args,timeout=900):
   commands.append(args)
   if args[:2]==['image','inspect']:return json.dumps([{'Architecture':'amd64','Id':self.new['id']}])
   if 'up' in args and fail:raise RuntimeError('fixture readiness failure')
   return ''
  with patch.object(nas_operations,'lock',return_value=contextlib.nullcontext()),patch.object(nas_volume,'volume'),patch.object(nas_volume,'verify_mount'),patch.object(nas_runtime,'verify_daemon'),patch.object(nas_commands,'inventory',return_value=[{'service':'joplin','state':'running','health':'healthy'},{'service':'database','state':'running','health':'healthy'}] if running else []),patch.object(nas_commands,'wait_services') as wait,patch.object(u,'command',side_effect=command),patch.object(u,'assess_backup',return_value={'state':'verified','reason':'fixture'}):yield commands,wait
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
 def test_plan_id_is_required(self):
  u.save(self.c,self.app,{'id':'plan','state':'ready','plan':self.plan()})
  for args in ({},{'plan_id':'wrong'}):
   with self.assertRaises(RuntimeError):u.action(self.c,{'app':self.app,'operation':'apply',**args},False)
 def test_incomplete_backup_cannot_mutate_or_be_bypassed_by_old_checkbox(self):
  row=self.row();before=(self.root/'config/compose.env').read_bytes()
  with self.runtime() as (commands,wait),patch.object(u,'assess_backup',return_value={'state':'unknown','reason':'not verified'}):
   u.apply(self.c,self.app,row)
  self.assertEqual(row['state'],'awaiting_backup_confirmation');self.assertTrue(row['backup_confirmation'])
  self.assertFalse(any('up' in cmd for cmd in commands));self.assertEqual(before,(self.root/'config/compose.env').read_bytes())
  with self.assertRaises(RuntimeError):u.action(self.c,{'app':self.app,'operation':'apply','plan_id':'test','backup_confirmation':'forged'},False)
  token=row['backup_confirmation']
  with self.runtime(),patch.object(u,'assess_backup',side_effect=AssertionError('explicit override should be consumed')):
   result=u.action(self.c,{'app':self.app,'operation':'apply','plan_id':'test','backup_confirmation':token},False)
  self.assertEqual(result['upgrade']['state'],'succeeded');self.assertNotIn('backup_confirmation',result['upgrade'])
 def test_expired_risk_token_is_rejected(self):
  row=self.row();row.update(state='awaiting_backup_confirmation',backup_confirmation='old',backup_confirmation_expires=0);u.save(self.c,self.app,row)
  with self.assertRaisesRegex(RuntimeError,'失效'):u.action(self.c,{'app':self.app,'operation':'apply','plan_id':'test','backup_confirmation':'old'},False)
 def test_verified_backup_requires_no_user_declaration(self):
  row=self.row();row['state']='ready';u.save(self.c,self.app,row)
  with self.runtime():result=u.action(self.c,{'app':self.app,'operation':'apply','plan_id':'test'},False)
  self.assertEqual(result['upgrade']['state'],'succeeded')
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
