#!/usr/bin/env python3
"""Explicit cluster handoff: identity guards, archived state, no false backup success."""
import sys,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_pg_backup as pg
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);(self.root/'state').mkdir();self.c={'host':str(self.root),'project':'garden-test'}
  self.old={'system':'123','state':'ready','role':'garden_test_backup'};self.path=self.root/'state/native-postgres.json';self.path.write_text(json.dumps(self.old))
 def test_recycled_wal_failure_is_specific_without_raw_stderr(self):
  from types import SimpleNamespace
  from unittest.mock import Mock
  base=pg.Base.__new__(pg.Base);base.producer=SimpleNamespace(error=b'private URL: requested WAL segment x has already been removed')
  base.tap=Mock();base.tap.finish.side_effect=RuntimeError('generic producer failure')
  with self.assertRaisesRegex(pg.IntegrityError,'WAL was recycled') as caught:base.finish()
  self.assertNotIn('private',str(caught.exception))
 def test_wal_retention_budget_is_finite_and_no_silent_lowering(self):
  for value in (0,63,1025,True,'256'):
   with self.assertRaises(pg.IntegrityError):pg.wal_budget({'native_backup':{'postgres_wal_keep_mb':value}})
  with patch.object(pg,'admin') as admin:
   self.assertTrue(pg.retain_wal(self.c,{'wal_keep_bytes':512*1024**2},apply=True));admin.assert_not_called()
   self.assertFalse(pg.retain_wal(self.c,{'wal_keep_bytes':0}));admin.assert_not_called()
 def test_retention_reload_requires_space_and_verified_effect(self):
  from types import SimpleNamespace
  c={**self.c,'image':str(self.root/'db.img')}
  with patch.object(pg.shutil,'disk_usage',return_value=SimpleNamespace(free=0)),patch.object(pg,'admin') as admin:
   with self.assertRaises(pg.IntegrityError):pg.retain_wal(c,{'wal_keep_bytes':0},apply=True)
   admin.assert_not_called()
  with patch.object(pg.shutil,'disk_usage',return_value=SimpleNamespace(free=2*1024**3)),patch.object(pg,'admin',side_effect=['','t',str(256*1024**2)]) as admin:
   self.assertTrue(pg.retain_wal(c,{'wal_keep_bytes':0},apply=True));self.assertIn("256MB",admin.call_args_list[0].args[1])
 def test_registration_and_handoff_history_are_registered_for_capture(self):
  from nas_apps import APPS
  paths={path for spec in APPS.values() for path in spec.get('backup_state_paths',[])}
  self.assertTrue({'state/native-postgres.json','state/native-postgres-history'}<=paths)
 def test_normal_preparation_still_rejects_silent_cluster_replacement(self):
  with patch.object(pg,'details',return_value={'system':'456'}),patch.object(pg,'admin',return_value='1'):
   with self.assertRaises(pg.IntegrityError):pg.prepare(self.c,apply=True)
  self.assertEqual(json.loads(self.path.read_text()),self.old)
 def test_wrong_identity_cannot_modify_or_provision(self):
  with patch.object(pg,'details',return_value={'system':'456'}),patch.object(pg,'prepare') as prepare:
   for old,new in [('999','456'),('123','789'),('123','123')]:
    with self.assertRaises(pg.IntegrityError):pg.rebind(self.c,old,new,apply=True)
   prepare.assert_not_called();self.assertEqual(json.loads(self.path.read_text()),self.old)
 def test_preview_has_no_mutation(self):
  with patch.object(pg,'details',return_value={'system':'456'}),patch.object(pg,'prepare') as prepare:
   self.assertEqual(pg.rebind(self.c,'123','456')['state'],'review_only');prepare.assert_not_called()
  self.assertEqual(json.loads(self.path.read_text()),self.old)
 def test_active_backup_blocks_rebinding(self):
  with patch.object(pg,'details',return_value={'system':'456'}),patch('nas_backup_control.status',return_value={'operation':{'state':'running'}}):
   with self.assertRaises(RuntimeError):pg.rebind(self.c,'123','456',apply=True)
 def test_archive_and_real_provision_required_before_success(self):
  def provision(c,apply=False):
   self.assertTrue(apply);self.assertEqual(json.loads(self.path.read_text())['state'],'preparing');return {'state':'ready','system':'456'}
  with patch.object(pg,'details',return_value={'system':'456'}),patch.object(pg,'prepare',side_effect=provision):r=pg.rebind(self.c,'123','456',apply=True)
  self.assertFalse(r['cloud_backup_complete']);self.assertTrue(r['new_baseline_required'])
  archive=json.loads((self.root/'state/native-postgres-history/123-to-456.json').read_text());self.assertEqual(archive['previous'],self.old)
 def test_failed_provision_remains_unready_and_preserves_old_record(self):
  with patch.object(pg,'details',return_value={'system':'456'}),patch.object(pg,'prepare',side_effect=RuntimeError('fixture')):
   with self.assertRaises(RuntimeError):pg.rebind(self.c,'123','456',apply=True)
  self.assertEqual(json.loads(self.path.read_text())['state'],'preparing');self.assertEqual(json.loads((self.root/'state/native-postgres-history/123-to-456.json').read_text())['previous'],self.old)
if __name__=='__main__':unittest.main()
