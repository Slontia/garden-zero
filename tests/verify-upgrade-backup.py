#!/usr/bin/env python3
"""Cloud coverage boundaries; no real data, network or container operations."""
import copy,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_upgrade_backup as b
class Tests(unittest.TestCase):
 def setUp(self):
  self.source={'uuid':'source','generation':12}
  self.db={'system':'system','timeline':1,'image':'image','flush_lsn':'0/A'}
  self.manifests={'data':{'producer':{'source_uuid':'source','creation_generation':12}},'database':{'producer':{'system':'system','timeline':1,'image':'image','end_lsn':10}},'configuration':{'producer':{'content':'config'}}}
 def test_matching_all_resources(self):self.assertTrue(b.matches(self.manifests,self.source,self.db,'config'))
 def test_new_writes_and_identity_changes_are_never_verified(self):
  for source,db,digest in [({**self.source,'generation':13},self.db,'config'),({**self.source,'uuid':'other'},self.db,'config'),(self.source,{**self.db,'flush_lsn':'0/B'},'config'),(self.source,{**self.db,'timeline':2},'config'),(self.source,self.db,'changed')]:
   self.assertFalse(b.matches(self.manifests,source,db,digest))
 def test_base_requires_completed_end_lsn(self):
  del self.manifests['database']['producer']['end_lsn']
  self.assertFalse(b.matches(self.manifests,self.source,self.db,'config'))
  self.manifests['database']['result']={'end_lsn':10}
  self.assertTrue(b.matches(self.manifests,self.source,self.db,'config'))
 def test_failures_are_unknown_and_do_not_expose_credentials(self):
  with patch.object(b,'inspect',side_effect=RuntimeError('password-secret')),self.assertLogs('nas_upgrade_backup',level='WARNING') as logs:r=b.assess({})
  self.assertEqual(r['state'],'unknown');self.assertNotIn('password-secret',str(r)+str(logs.output))
 def test_missing_or_incomplete_accounts_never_open_transport(self):
  with patch('nas_native_config.enabled',return_value=True),patch('nas_cloud_state.metadata',return_value={'accounts':[]}):self.assertEqual(b.assess({})['state'],'missing')
  with patch('nas_native_config.enabled',return_value=True),patch('nas_cloud_state.metadata',return_value={'accounts':[{'backup':{'state':'success','resources':{'data':{'commit':'one'}}}}]}):self.assertEqual(b.assess({})['state'],'incomplete')
 def test_old_archive_is_compared_by_content_without_rewriting_history(self):
  import io,tarfile,tempfile,hashlib
  from nas_config_content import fingerprint
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'config.tar'
   with tarfile.open(path,'w') as archive:
    member=tarfile.TarInfo('system/config/example');member.size=4;archive.addfile(member,io.BytesIO(b'data'))
   payload=path.read_bytes()
   class Repo:
    def restore(self,ident,write):self.restored=ident;write(payload)
   repo=Repo();value=b.archived_configuration(repo,{'id':'old','bytes':len(payload)})
   self.assertEqual(value,fingerprint(path));self.assertEqual(repo.restored,'old')
   with self.assertRaises(ValueError):b.archived_configuration(repo,{'id':'old','bytes':len(payload)-1})
 def test_inspection_checks_real_comparison_and_rejects_moving_sources(self):
  import contextlib
  from unittest.mock import Mock
  manifests=copy.deepcopy(self.manifests)
  for key,value in manifests.items():value['id']=key
  repo=Mock();repo.head.side_effect=lambda key,minimum:{'commit':key};repo.manifest.side_effect=lambda key:copy.deepcopy(manifests[key])
  source=Mock();source.source.return_value=self.source
  client=Mock();client.identity.return_value=self.db
  account={'id':'fixture','native_repository':{'state':'ready','id':'repository'},'backup':{'resources':{k:{'commit':k,'sequence':1} for k in b.RESOURCES}}}
  with patch('nas_native_config.enabled',return_value=True),patch('nas_cloud_state.metadata',return_value={'accounts':[account]}),patch('nas_runtime.user_mode',return_value=False),patch('nas_btrfs_stream.Snapshots',return_value=source),patch('nas_pg_backup.Client',return_value=client),patch('nas_recovery_secret.password',return_value=b'fixture'),patch('nas_objects.RcloneStore',return_value=contextlib.nullcontext(object())),patch('nas_stream.Repository',return_value=repo),patch.object(b,'configuration_hash',return_value='config'):
   self.assertEqual(b.assess({})['state'],'verified')
   source.source.side_effect=[self.source,{**self.source,'generation':13}]
   self.assertEqual(b.assess({})['state'],'unknown')
if __name__=='__main__':unittest.main()
