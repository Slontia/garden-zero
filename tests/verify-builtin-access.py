#!/usr/bin/env python3
"""Isolated built-in lifecycle/ownership checks; no live service changes."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import tempfile,unittest
from unittest.mock import patch
import nasctl as n
import nas_lifecycle, nas_commands, nas_operations
import nas_apps as apps
import nas_builtin as builtin

class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
  self.lock=patch.object(n,'LOCK_ROOT',self.root/'locks');self.lock.start();self.runtime=patch.object(nas_operations,'runtime_dir',return_value=self.root/'locks');self.runtime.start()
  (self.root/'state').mkdir();self.c={'host':str(self.root),'autostart':['smb']}
 def tearDown(self):self.runtime.stop();self.lock.stop();self.temp.cleanup()
 def test_builtin_is_not_an_application(self):
  self.assertNotIn('files',apps.APPS);self.assertNotIn('smb',apps.APPS)
  owners=[key for key,row in apps.APPS.items() if 'smb' in row['modules']]
  self.assertEqual(owners,['platform'])
  self.assertNotIn('smb',apps.backup_services(n.MODULES))
 def test_dispatch_and_boolean_validation(self):
  with patch.object(nas_lifecycle,'start') as start:
   n.action(self.c,{'action':'builtin-power','capability':'smb','enabled':True})
   start.assert_called_once_with(self.c,'smb')
   for key,value in [('smb','true'),('../smb',True),('meta',False)]:
    with self.assertRaises(RuntimeError):builtin.power(self.c,key,value)
   self.assertEqual(start.call_count,1)
 def test_maintenance_and_same_builtin_exclude_power(self):
  with patch.object(nas_lifecycle,'start') as start:
   with n.lock():
    with self.assertRaises(RuntimeError):builtin.power(self.c,'smb',True)
   with n.resource_lock('builtin-smb',{'enabled':True}):
    with self.assertRaises(RuntimeError):builtin.power(self.c,'smb',False)
   start.assert_not_called()
 def test_other_application_can_run_concurrently(self):
  with n.application_lock('git',{'enabled':True}),patch.object(nas_lifecycle,'stop') as stop:
   builtin.power(self.c,'smb',False);stop.assert_called_once_with(self.c,'smb')
 def test_failure_releases_lock_and_keeps_error(self):
  with patch.object(nas_lifecycle,'start',side_effect=RuntimeError('volume missing')):
   with self.assertRaisesRegex(RuntimeError,'volume missing'):builtin.power(self.c,'smb',True)
  self.assertEqual(n.application_operations(),{})
  with n.lock():pass
 def test_snapshot_distinguishes_selection_and_health(self):
  with patch.object(nas_commands,'inventory',return_value=[]):
   row=builtin.snapshot(self.c)['capabilities']['smb'];self.assertTrue(row['selected']);self.assertFalse(row['ready'])
  for health,ready in [('unhealthy',False),('healthy',True)]:
   with patch.object(nas_commands,'inventory',return_value=[{'service':'smb','state':'running','health':health}]):
    row=builtin.snapshot(self.c)['capabilities']['smb'];self.assertEqual(row['ready'],ready);self.assertEqual(row['share'],'nas')
 def test_independent_smb_host_does_not_change_other_origins(self):
  self.c['network_listeners']={'public_hosts':{'smb':'smb.example.test'},'public_ports':{'smb':445}}
  with patch.object(nas_commands,'inventory',return_value=[]):
   row=builtin.snapshot(self.c)['capabilities']['smb']
   self.assertEqual(row['host'],'smb.example.test');self.assertEqual(row['port'],445)

 def test_saved_smb_selection_is_retained(self):
  n.remember(self.c,['smb'],False);self.assertNotIn('smb',n.desired_state(self.c)['modules'])
  n.remember(self.c,['smb'],True);self.assertIn('smb',n.desired_state(self.c)['modules'])

if __name__=='__main__':unittest.main(verbosity=2)
