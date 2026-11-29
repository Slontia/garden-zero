#!/usr/bin/env python3
"""Configured endpoints and new-instance permissions without business lifecycle changes."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import unittest,json,importlib.util,tempfile,subprocess
from unittest.mock import patch
from nas_ports import configured,local,DEFAULTS
import deploy,nas_database,nas_sync,nas_joplin

def module(name):
 spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().parents[1]/'scripts'/(name+'.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
class Tests(unittest.TestCase):
 def test_defaults_and_overrides_share_one_map(self):
  self.assertEqual(configured({}),DEFAULTS);self.assertEqual(local({'ports':{'knowledge':18082}},'knowledge','/api/ping'),'http://127.0.0.1:18082/api/ping')
 def test_compose_and_environment_have_every_configured_port(self):
  m=module('write-environment');tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);host=Path(tmp.name);(host/'config').mkdir();ports={key:30000+i for i,key in enumerate(DEFAULTS)}
  from nas_apps import APPS
  remote={'provider':'external','proxy_address':'host-gateway','origins':{app['public_origin_key']:'https://'+app['public_origin_key']+'.example.invalid' for app in APPS.values() if app.get('public_origin_key')}}
  c={'host':str(host),'mount':'/fixture/custom-database','data':'/fixture/data','remote_access':remote,'ports':ports}
  with patch.object(m,'resolve',return_value=({},[])):m.generate(c)
  env=(host/'config/compose.env').read_text();compose=(Path(__file__).resolve().parents[1]/'compose/nas.yml').read_text()
  self.assertIn('NAS_POSTGRES_DATA=/fixture/custom-database/postgres',env);self.assertIn('source: ${NAS_POSTGRES_DATA}',compose)
  for key,port in ports.items():self.assertIn('NAS_'+key.upper()+'_PORT='+str(port),env);self.assertIn('NAS_'+key.upper()+'_PORT',compose)
 def test_port_probe_uses_configured_values_without_starting_services(self):
  ports={key:30000+i for i,key in enumerate(DEFAULTS)}
  with patch('deploy.subprocess.check_output',return_value=''),patch('socket.socket') as socket:
   deploy.check_ports({'project':'fixture','ports':ports})
  probed={c.args[0][1] for c in socket.return_value.__enter__.return_value.bind.call_args_list};self.assertEqual(probed,set(ports.values()))
 def test_occupied_foreign_port_is_not_taken_over(self):
  row={'NetworkSettings':{'Ports':{'1/tcp':[{'HostPort':'18080','HostIp':'127.0.0.1'}]}},'Config':{'Labels':{'com.docker.compose.project':'other'}}}
  with patch('deploy.subprocess.check_output',side_effect=['id',json.dumps([row])]):
   with self.assertRaisesRegex(RuntimeError,'another service'):deploy.check_ports({'project':'fixture','ports':{'meta':18080}})
 def test_native_directory_owners_are_declared_in_application_registry(self):
  from nas_apps import APPS
  for app in APPS.values():
   if app.get('data_owner'):
    self.assertTrue(app.get('data_paths'));self.assertFalse(app.get('data_read_only',False));self.assertTrue(all(type(v) is int and v>=0 for v in app['data_owner'].values()))
 def test_sync_adapter_requests_configured_local_port(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'state/syncthing').mkdir(parents=True);(root/'state/syncthing/config.xml').write_text('<configuration><gui><apikey>fixture</apikey></gui></configuration>')
   with patch('nas_sync.urllib.request.build_opener') as opener:
    opener.return_value.open.return_value.__enter__.return_value.read.return_value=b'{}';nas_sync.api({'host':tmp,'ports':{'syncthing':18384}},'system/status')
   self.assertEqual(opener.return_value.open.call_args.args[0].full_url,'http://127.0.0.1:18384/rest/system/status')
if __name__=='__main__':unittest.main()
