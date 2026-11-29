#!/usr/bin/env python3
"""Optional ingress/lifecycle tests in private directories; no network/container changes."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import tempfile,json,unittest,importlib.util
from unittest.mock import patch,Mock
import nas_remote as remote,nasctl,nas_sso
class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);(self.root/'state').mkdir();self.c={'mount':str(self.root/'database'),'host':str(self.root),'autostart':['meta'],'remote_access':{'provider':'local'}}
 def test_local_does_not_force_network_module(self):self.assertNotIn('tailscale',nasctl.MODULES);self.assertNotIn('tailscale',nasctl.desired_state(self.c)['modules'])
 def test_external_never_probes_tailscale(self):
  self.c['remote_access']={'provider':'external','origins':{'meta':'https://nas.example.com','immich':'https://photos.example.com','knowledge':'https://notes.example.com'}}
  with patch('subprocess.check_output',side_effect=AssertionError('NAS must not query a network daemon')) as query:
   self.assertEqual(remote.network_status(self.c)['provider'],'external');self.assertEqual(remote.endpoints(self.c)['files'],'https://nas.example.com/files')
  query.assert_not_called();self.assertNotIn('tailscale',nasctl.desired_state(self.c)['modules'])
 def test_external_component_not_restored_from_saved_selection(self):
  self.c['remote_access']={'provider':'external'};(self.root/'state/desired-modules.json').write_text(json.dumps({'schema':1,'modules':['meta','tailscale'],'ml_preference':False}));
  with self.assertRaises(RuntimeError):nasctl.desired_state(self.c)
 def test_legacy_network_requires_explicit_migration(self):
  self.c['remote_access']={'provider':'tailscale','managed':True}
  with self.assertRaises(RuntimeError):remote.settings(self.c)
 def test_local_ignores_stale_external_addresses(self):
  (self.root/'state/remote.json').write_text('{"name":"old.ts.net","meta":"https://old.ts.net"}');self.assertEqual(remote.endpoints(self.c),{})
 def test_unknown_provider_and_cross_provider_cert_dependency_refused(self):
  for value in ({'provider':'typo'},{'provider':'external','certificate_source':'tailscale'}):
   self.c['remote_access']=value
   with self.assertRaises(RuntimeError):remote.settings(self.c)
 def test_public_services_are_derived_from_registration(self):
  from nas_apps import APPS
  self.c['remote_access']={'provider':'external','origins':{'meta':'https://nas.example.com','immich':'https://photos.example.com','knowledge':'https://notes.example.com'}}
  with patch('nas_apps.APPS',{**APPS,'future-service':{'public_origin_key':'future'}}):
   with self.assertRaises(RuntimeError):remote.endpoints(self.c)
   self.c['remote_access']['origins']['future']='https://future.example.com';self.assertEqual(remote.endpoints(self.c)['future'],'https://future.example.com')
 def test_local_environment_does_not_require_vpn_image(self):
  source=Path(__file__).resolve().parents[1]/'scripts/write-environment.py';spec=importlib.util.spec_from_file_location('ingress_environment',source);environment=importlib.util.module_from_spec(spec);spec.loader.exec_module(environment)
  project=Path(__file__).resolve().parents[2];self.c['root']=str(project);locks=json.loads((project/'core/templates/versions.lock.json').read_text());byref={(item['source'] if key in environment.LOCAL else item['image']):item for key,item in locks.items()}
  def inspect(args,**kwargs):
   item=byref[args[-1]];return json.dumps([{'Id':item.get('id','sha256:'+'f'*64),'Architecture':item.get('architecture','amd64')}])
  with patch.object(environment.subprocess,'check_output',side_effect=inspect):versions,missing=environment.resolve(self.c)
  self.assertFalse(missing);self.assertNotIn('TAILSCALE_IMAGE',versions);self.assertNotIn('CADDY_IMAGE',versions)
 def test_full_stop_does_not_take_ownership_of_external_network(self):
  self.c['remote_access']={'provider':'external'}
  rows=[{'service':service,'state':'exited','exit_code':0} for services in nasctl.MODULES.values() for service in services]
  with patch('nas_recovery.pause'),patch('nas_storage.configured',return_value=False),patch.object(nasctl,'unmount'),patch.object(nasctl,'inventory',return_value=rows),patch.object(nasctl,'compose') as compose,patch.object(nasctl,'audit'):
   nasctl.stop(self.c,'all',remember_selection=False)
  self.assertTrue(compose.called)
  self.assertNotIn('tailscale',[value for call in compose.call_args_list for value in call.args[1:]])
 def test_tcp_listeners_are_explicit_and_validated(self):
  self.c['data']=str(self.root/'data')
  source=Path(__file__).resolve().parents[1]/'scripts/write-environment.py';spec=importlib.util.spec_from_file_location('network_environment',source);environment=importlib.util.module_from_spec(spec);spec.loader.exec_module(environment)
  with patch.object(environment,'resolve',return_value=({},[])):
   self.assertEqual(environment.generate(self.c,write=False)['state'],'validated')
   for value in ({'tcp_ipv4':'0.0.0.0'},{'tcp_ipv6':'::'},{'tcp_ipv4':'host.invalid'}):
    self.c['network_listeners']=value
    with self.assertRaises((RuntimeError,ValueError)):environment.generate(self.c,write=False)
 def test_origins_reject_credentials_and_paths(self):
  for value in ('http://example.com','https://user:pass@example.com','https://example.com/path','https://example.com/?x=1'):
   with self.assertRaises(RuntimeError):remote.validate_origin(value)
if __name__=='__main__':unittest.main()
