#!/usr/bin/env python3
"""Model capability safety, persistence and truthful progress; no live mutations."""
import contextlib,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_intelligence as controller
import nas_immich_ml as adapter
from nas_apps import APPS
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.host=Path(self.tmp.name);(self.host/'state').mkdir();(self.host/'config').mkdir();(self.host/'cache/ml').mkdir(parents=True);(self.host/'state/app-intelligence').mkdir()
  disk=patch.object(adapter.shutil,'disk_usage',return_value=Mock(free=100*1024**3));disk.start();self.addCleanup(disk.stop)
  self.c={'host':str(self.host),'project':'fixture'};self.client=adapter.Intelligence(self.c,'immich',APPS['immich']['intelligence'])
 def test_empty_queue_is_not_full_completion(self):
  result=adapter.progress(4153,4152,{'statistics':{}})
  self.assertEqual(result['remaining'],1);self.assertEqual(result['state'],'incomplete')
 def test_paused_running_failed_and_complete_are_distinct(self):
  self.assertEqual(adapter.progress(2,2,{'statistics':{}})['state'],'complete')
  self.assertEqual(adapter.progress(2,2,{'statistics':{'active':1}})['state'],'running')
  self.assertEqual(adapter.progress(2,2,{'statistics':{'failed':1}})['state'],'incomplete')
  self.assertEqual(adapter.progress(2,1,{'isPaused':True,'statistics':{'paused':1}})['state'],'paused')
 def test_unknown_application_model_and_missing_consent_are_refused(self):
  with self.assertRaises(RuntimeError):controller.capability('git')
  with self.assertRaises(RuntimeError):self.client.validate_model('../../secret')
  with self.assertRaises(RuntimeError):controller.action(self.c,{'app':'immich','operation':'switch-model','model':adapter.MODELS[0]['id']})
 def test_interrupted_process_is_not_shown_as_running(self):
  controller.save(self.c,'immich',{'state':'switching','committing':True,'pid':123,'process_start':'0'})
  with patch('nas_backup_control.alive',return_value=False):result=controller.state(self.c,'immich')
  self.assertEqual(result['state'],'interrupted');self.assertTrue(result['committing'])
 def test_public_state_does_not_expose_process_or_credentials(self):
  self.assertEqual(controller.public({'model':'x','secret':'private','pid':123,'process_start':'0'}),{'model':'x'})
 def test_symlink_state_is_refused(self):
  controller.directory(self.c);(self.host/'state/app-intelligence/immich.json').symlink_to(self.host/'config')
  with self.assertRaises(RuntimeError):controller.state(self.c,'immich')
 def switch_fixture(self):
  self.path=self.host/'config/immich.json';self.original={'oauth':{'clientSecret':'fixture-secret'},'machineLearning':{'urls':['http://ml:3003'],'facialRecognition':{'modelName':'buffalo_l'},'clip':{'modelName':adapter.MODELS[0]['id']}}};self.path.write_text(json.dumps(self.original))
  self.row={'model':adapter.MODELS[-1]['id']};self.updates=[]
  return lambda **kw:self.updates.append(kw)
 def test_failed_model_validation_preserves_all_configuration(self):
  update=self.switch_fixture()
  with patch.object(self.client,'ready'),patch('nas_upgrade_guard.ensure_start'),patch.object(self.client,'admin',return_value=[{'name':n,'isPaused':False,'statistics':{}} for n in ('smartSearch','faceDetection','facialRecognition')]),patch.object(self.client,'preflight',side_effect=RuntimeError('bad download')):
   with self.assertRaises(RuntimeError):self.client.switch(self.row,update)
  self.assertEqual(json.loads(self.path.read_text()),self.original);self.assertFalse(self.updates)
 def test_running_search_blocks_model_switch(self):
  update=self.switch_fixture()
  with patch.object(self.client,'ready'),patch('nas_upgrade_guard.ensure_start'),patch.object(self.client,'admin',return_value=[{'name':'smartSearch','isPaused':False,'statistics':{'waiting':1}}]),patch.object(self.client,'preflight') as pre:
   with self.assertRaises(RuntimeError):self.client.switch(self.row,update)
   pre.assert_not_called()
 def test_switch_retains_oauth_face_model_and_queues_only_search(self):
  update=self.switch_fixture();calls=[]
  def admin(path,*args):
   calls.append((path,args))
   if path=='/queues':return [{'name':n,'isPaused':False,'statistics':{}} for n in ('smartSearch','faceDetection','facialRecognition')]
   if path=='/system-config':return {'machineLearning':{'clip':{'modelName':self.row['model']}}}
   return {}
  with patch.object(self.client,'ready'),patch('nas_upgrade_guard.ensure_start'),patch.object(self.client,'preflight'),patch.object(self.client,'admin',side_effect=admin),patch('nas_volume.volume'),patch('nas_volume.verify_mount'),patch('nas_commands.compose') as compose,patch('nas_commands.wait_services'):
   self.client.switch(self.row,update)
  changed=json.loads(self.path.read_text());self.assertEqual(changed['oauth'],self.original['oauth']);self.assertEqual(changed['machineLearning']['facialRecognition'],self.original['machineLearning']['facialRecognition'])
  self.assertEqual(calls[-1],('/jobs/smartSearch',({'command':'start','force':True},'PUT')));self.assertEqual(compose.call_args.args[-1],'immich-server');self.assertTrue(self.updates[0]['committing'])
 def test_backing_capacity_budget_precedes_model_download(self):
  update=self.switch_fixture()
  with patch.object(self.client,'ready'),patch('nas_upgrade_guard.ensure_start'),patch.object(self.client,'admin',return_value=[{'name':n,'isPaused':False,'statistics':{}} for n in ('smartSearch','faceDetection','facialRecognition')]),patch('nas_capacity.specifications',return_value=[{'runtime_capacity':True,'minimum_free':16*1024**3}]),patch('nas_capacity.sample',return_value={'free':18*1024**3}),patch.object(self.client,'preflight') as pre:
   with self.assertRaisesRegex(RuntimeError,'宿主存储余量不足'):self.client.switch(self.row,update)
   pre.assert_not_called()
  self.assertEqual(json.loads(self.path.read_text()),self.original)
 def test_face_switch_requires_separate_destructive_confirmation(self):
  with self.assertRaisesRegex(RuntimeError,'单独确认'):
   controller.action(self.c,{'app':'immich','operation':'switch-model','kind':'face','model':'antelopev2','confirmed':True})
 def test_face_switch_retains_search_and_tracks_new_generation(self):
  update=self.switch_fixture();self.row.update(kind='face',model='antelopev2');calls=[]
  def admin(path,*args):
   calls.append((path,args))
   if path=='/queues':return [{'name':n,'isPaused':False,'statistics':{}} for n in ('smartSearch','faceDetection','facialRecognition')]
   if path=='/system-config':return {'machineLearning':{'facialRecognition':{'modelName':'antelopev2'}}}
   return {}
  with patch.object(self.client,'ready'),patch('nas_upgrade_guard.ensure_start'),patch.object(self.client,'preflight_face') as pre,patch.object(self.client,'admin',side_effect=admin),patch('nas_volume.volume'),patch('nas_volume.verify_mount'),patch('nas_commands.compose'),patch('nas_commands.wait_services'):
   self.client.switch(self.row,update);pre.assert_called_once()
  saved=json.loads(self.path.read_text());self.assertEqual(saved['machineLearning']['clip'],self.original['machineLearning']['clip']);self.assertEqual(saved['oauth'],self.original['oauth'])
  self.assertEqual(calls[-1],('/jobs/faceDetection',({'command':'start','force':True},'PUT')))
  self.assertEqual(self.client.generations()['face']['model'],'antelopev2');self.assertIn('started',self.client.generations()['face'])
 def test_rebuilt_faces_do_not_count_previous_generation(self):
  self.switch_fixture();controller.save(self.c,'immich-generations',{'face':{'model':'buffalo_l','started':'2026-01-01T00:00:00+00:00'}})
  def admin(path,*args):
   if path=='/queues':return [{'name':n,'isPaused':False,'statistics':{}} for n in ('smartSearch','faceDetection','facialRecognition')]
   return self.original
  rows=[{'service':'immich-server','state':'running','health':'healthy'}]
  with patch('nas_commands.inventory',return_value=rows),patch.object(self.client,'admin',side_effect=admin),patch.object(self.client,'query',return_value={'total':3,'indexed':3,'detected':1}) as query:
   result=self.client.status();self.assertEqual(result['detection']['remaining'],2);self.assertIn('2026-01-01',query.call_args.args[0])
 def test_external_cache_budget_uses_destination_not_runtime_backing_volume(self):
  self.client.c['cache_storage']={'machine_learning':{'minimum_free':1024**3}}
  with patch('nas_cache.verify',return_value=self.host/'cache/ml'),patch('nas_capacity.specifications',return_value=[{'runtime_capacity':True,'minimum_free':16*1024**3}]),patch('nas_capacity.sample',return_value={'free':17*1024**3}) as sample:
   self.client.capacity(adapter.MODELS[-1]);sample.assert_not_called()
 def test_statistics_failure_returns_unknown_without_fabricated_counts(self):
  self.switch_fixture()
  with patch('nas_commands.inventory',return_value=[]):result=self.client.status()
  self.assertEqual(result['state'],'unavailable');self.assertNotIn('search',result)
 def test_prepared_model_rechecks_jobs_before_configuration_change(self):
  update=self.switch_fixture()
  with patch.object(self.client,'ready'),patch.object(self.client,'admin',return_value=[{'name':'smartSearch','isPaused':False,'statistics':{'waiting':1}}]),patch.object(self.client,'preflight') as pre:
   with self.assertRaises(RuntimeError):self.client.switch(self.row,update,prepared=True)
   pre.assert_not_called()
  self.assertEqual(json.loads(self.path.read_text()),self.original)
if __name__=='__main__':unittest.main()
