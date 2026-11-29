#!/usr/bin/env python3
"""Portable path contracts in temporary directories; no installs or disk changes."""
import sys
sys.dont_write_bytecode=True
import importlib.util,os,tempfile,unittest,subprocess
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import nas_paths,nas_storage

class Tests(unittest.TestCase):
 def test_source_default_follows_checkout(self):
  with patch.dict(os.environ,{},clear=True):
   self.assertEqual(nas_paths.config_path('/opt/garden/core/scripts/nasctl.py'),Path('/opt/garden/system/config/config.json'))
 def test_installed_default_follows_runtime(self):
  with patch.dict(os.environ,{},clear=True):
   self.assertEqual(nas_paths.config_path('/srv/garden-state/installed/nasctl.py'),Path('/srv/garden-state/config/config.json'))
 def test_explicit_config_and_spaces(self):
  with patch.dict(os.environ,{'NAS_HOST_CONFIG':'/srv/garden state/config/config.json'}):
   self.assertEqual(str(nas_paths.config_path(__file__)),'/srv/garden state/config/config.json')
 def test_unsafe_paths_refused(self):
  for path in ('relative/path','/','/srv/../etc','/srv/x\nnext','/srv/$HOME'):
   with self.assertRaises(RuntimeError):nas_paths.absolute(path,'test')
 def test_render_units_for_different_machine(self):
  source=Path(__file__).resolve().parents[1]/'scripts/install-host.py'
  spec=importlib.util.spec_from_file_location('portable_install',source);installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)/'checkout';host=Path(tmp)/'runtime with spaces'
   # Copy source only into the fixture, never a user's runtime or credentials.
   import shutil
   shutil.copytree(source.parents[1],root/'core')
   c={'project':'nas','root':str(root),'host':str(host),'data':'/srv/garden-disk/data','mount':'/run/garden-db','image':str(host/'databases/postgres.img')}
   files=installer.bundle(c)
   for name in ('nas-agent.service','nas-session.service','nas-soak.service'):
    unit=files[Path('/etc/systemd/system')/name].decode()
    self.assertNotIn('/mnt/c/nas',unit);self.assertIn('NAS_HOST_CONFIG='+str(host/'config/config.json'),unit)
    self.assertIn('"'+str(host/'installed'),unit)
   self.assertIn(host/'installed/nas_paths.py',files)
   units=Path(tmp)/'units';units.mkdir()
   (units/'nas-agent.service').write_bytes(files[Path('/etc/systemd/system/nas-agent.service')])
   installer.verify_owner(c,units)
   with self.assertRaisesRegex(RuntimeError,'another runtime'):installer.verify_owner({**c,'host':'/other/runtime'},units)
 def test_mount_is_configurable_without_weakening_identity(self):
  c={'root':'/opt/garden','host':'/var/lib/garden','mount':'/run/garden-db','data':'/srv/garden-disk/data','data_storage':{'driver':'btrfs','mount':'/srv/garden-disk','subvolume':'data','uuid':'12345678-1234-1234-1234-123456789abc','partuuid':'23456789-1234-1234-1234-123456789abc','partition_bytes':2048}}
  self.assertEqual(nas_storage.specification(c)[1],Path('/srv/garden-disk'))
  c['data_storage']['uuid']='wrong'
  with self.assertRaises(RuntimeError):nas_storage.specification(c)
 def test_deployment_files_cannot_hide_in_user_data(self):
  with self.assertRaises(RuntimeError):nas_paths.validate({'root':'/opt/garden','host':'/srv/data/system','data':'/srv/data','mount':'/run/db','image':'/srv/data/system/db.img'})
 def test_systemd_specifiers_escaped(self):self.assertEqual(nas_paths.systemd_quote('/srv/100%/file'),'"/srv/100%%/file"')
 def test_shell_entrypoints_pass_canonical_default_config(self):
  checkout=Path(__file__).resolve().parents[2]
  with tempfile.TemporaryDirectory() as tmp:
   directory=Path(tmp)
   for name,body in {'sudo':'printf "%s\\n" "$@"','pidof':'echo 1','nsenter':'printf "NAS_HOST_CONFIG=%s\\n" "$NAS_HOST_CONFIG"'}.items():
    script=directory/name;script.write_text('#!/bin/sh\n'+body+'\n');script.chmod(0o755)
   env={**os.environ,'PATH':str(directory)+':'+os.environ.get('PATH','')};env.pop('NAS_HOST_CONFIG',None)
   for script in ('core/scripts/host-command.sh','core/deploy.sh'):
    result=subprocess.run(['bash',str(checkout/script),'status'],env=env,capture_output=True,text=True,check=True)
    value=next(line.split('=',1)[1] for line in result.stdout.splitlines() if line.startswith('NAS_HOST_CONFIG='))
    self.assertEqual(value,str(checkout/'system/config/config.json'));self.assertNotIn('..',Path(value).parts)

if __name__=='__main__':unittest.main()
