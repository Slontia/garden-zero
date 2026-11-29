#!/usr/bin/env python3
"""Fresh-setup fixtures: no physical formatting, production configuration or services."""
import sys
sys.dont_write_bytecode=True
import importlib.util,tempfile,unittest,json,os,subprocess,hashlib
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from types import SimpleNamespace
import initialize as setup
from nas_ports import configured,local
U='12345678-1234-1234-1234-123456789abc';P='23456789-1234-1234-1234-123456789abc'
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='garden-setup-');self.addCleanup(self.tmp.cleanup);self.base=Path(self.tmp.name);self.root=self.base/'source checkout';(self.root/'core/scripts').mkdir(parents=True);self.pool=self.base/'pool';self.pool.mkdir();self.host=self.base/'private system'
  self.spec={'driver':'btrfs','mount':str(self.pool),'uuid':U,'partuuid':P,'partition_bytes':10**12}
  for target,value in [('initialize.prerequisites',None),('initialize.probe_volume',self.spec),('deploy.check_ports',None)]:
   p=patch(target,side_effect=(lambda *_:dict(self.spec))) if target=='initialize.probe_volume' else patch(target,return_value=value);p.start();self.addCleanup(p.stop)
  disk=patch('initialize.shutil.disk_usage',return_value=SimpleNamespace(free=128*1024**3));disk.start();self.addCleanup(disk.stop)
  self.kw={'root':self.root,'host':self.host,'data_mount':self.pool,'database_mount':str(self.base/'db')}
 def test_plan_is_readonly_and_has_only_safe_defaults(self):
  before=list(self.base.rglob('*'));p=setup.plan(**self.kw)
  self.assertEqual(before,list(self.base.rglob('*')));self.assertFalse(p['physical_disk_format']);c=p['config'];self.assertEqual(c['host'],str(self.host));self.assertEqual(c['autostart'],['meta','postgres']);self.assertFalse(c['ml_enabled']);self.assertEqual(c['remote_access'],{'provider':'local'});self.assertEqual(c['data_storage']['partuuid'],P)
 def test_independent_paths_and_custom_ports(self):
  p=setup.plan(**{**self.kw,'database_mount':str(self.base/'db mount')},image=self.base/'database/custom.img',backup_root=self.base/'backups',ports={'meta':18080,'knowledge':18082})
  self.assertEqual(local(p['config'],'meta'), 'http://127.0.0.1:18080');self.assertEqual(p['config']['image'],str(self.base/'database/custom.img'))
 def test_sources_and_system_can_share_data_volume_as_sibling_paths(self):
  root=self.pool/'checkout';(root/'core/scripts').mkdir(parents=True)
  p=setup.plan(root=root,host=root/'system',data_mount=self.pool,database_mount=str(self.base/'db'));self.assertEqual(p['config']['data'],str(self.pool/'data'))
 def test_existing_config_or_partial_runtime_is_never_reinitialized(self):
  self.host.mkdir();f=self.host/'old-database';f.write_bytes(b'keep')
  with self.assertRaisesRegex(RuntimeError,'nonempty'):setup.plan(**self.kw)
  self.assertEqual(f.read_bytes(),b'keep')
 def test_existing_user_data_and_image_are_refused(self):
  (self.pool/'data').mkdir();(self.pool/'data/photo').write_bytes(b'photo')
  with self.assertRaisesRegex(RuntimeError,'Data path already exists'):setup.plan(**self.kw)
  self.assertEqual((self.pool/'data/photo').read_bytes(),b'photo')
  f=self.base/'existing.img';f.write_bytes(b'database')
  with self.assertRaises(RuntimeError):setup.plan(**self.kw,subvolume='new',image=f)
  self.assertEqual(f.read_bytes(),b'database')
 def test_symlinks_and_dangerous_overlaps_refused(self):
  link=self.base/'linked';link.symlink_to(self.root,target_is_directory=True)
  with self.assertRaisesRegex(RuntimeError,'Linked'):setup.plan(**{**self.kw,'host':link})
  for key,value in [('host',self.pool/'data/system'),('database_mount',str(self.root)),('image',self.pool/'data/pg.img'),('backup_root',self.pool)]:
   with self.subTest(key=key),self.assertRaises(RuntimeError):setup.plan(**{**self.kw,key:value})
 def test_ports_are_bounded_unique_and_known(self):
  for ports in ({'meta':0},{'meta':True},{'meta':8082},{'unknown':12345},[]):
   with self.subTest(ports=ports),self.assertRaises(RuntimeError):setup.plan(**self.kw,ports=ports)
 def test_volume_change_after_preview_leaves_marker_without_formatting(self):
  p=setup.plan(**self.kw)
  with patch('initialize.probe_volume',return_value={**self.spec,'uuid':P}),patch('initialize.protect_windows'),patch('initialize.allocate_image') as image:
   with self.assertRaisesRegex(RuntimeError,'volume changed'):setup.initialize(p,'fixture-password-material')
  image.assert_not_called();self.assertTrue((self.host/'state/initialization-started.json').exists());self.assertFalse((self.host/'config/config.json').exists())
 def test_new_sparse_regular_image_formats_through_held_fd_only(self):
  path=self.base/'new.img';calls=[]
  def run(args,**kw):
   self.assertEqual(args[0],'mkfs.ext4');self.assertTrue(args[-1].startswith('/proc/self/fd/'));fd=kw['pass_fds'][0];self.assertEqual(os.fstat(fd).st_size,8*1024**2);calls.append(args)
  def command(args):return 'ext4' if args[0]=='findmnt' else ''
  with patch('initialize.command',side_effect=command),patch('initialize.subprocess.run',side_effect=run),patch('initialize.subprocess.check_output',return_value=U+'\n'):
   self.assertEqual(setup.allocate_image(path,8*1024**2),U)
  self.assertEqual(len(calls),1)
  with self.assertRaises(FileExistsError):setup.allocate_image(path,8*1024**2)
 def test_initialize_creates_private_credentials_and_registered_paths(self):
  p=setup.plan(**self.kw)
  def subvolume(args,**kw):self.assertEqual(args[:3],['btrfs','subvolume','create']);Path(args[3]).mkdir()
  with patch('initialize.protect_windows'),patch('initialize.allocate_image',return_value=U),patch('initialize.subprocess.run',side_effect=subvolume):config=setup.initialize(p,'fixture-password-material')
  c=json.loads(config.read_text());self.assertEqual(c['image_uuid'],U);self.assertTrue((self.host/'state/initialization-completed.json').exists())
  admin=json.loads((self.host/'secrets/admin.json').read_text());self.assertEqual(admin['hash'],hashlib.scrypt(b'fixture-password-material',salt=bytes.fromhex(admin['salt']),n=16384,r=8,p=1).hex())
  self.assertEqual((self.pool/'data/joplin').stat().st_uid,1001);self.assertEqual((self.host/'secrets/backup-password').stat().st_mode&0o777,0o600)
  with self.assertRaises(RuntimeError):setup.initialize(p,'fixture-password-material')
 def test_insufficient_space_is_refused_without_writes(self):
  with patch('initialize.shutil.disk_usage',return_value=SimpleNamespace(free=1024**3)):
   with self.assertRaisesRegex(RuntimeError,'24 GiB'):setup.plan(**self.kw)
  self.assertFalse(self.host.exists())
 def test_real_ext4_image_is_small_new_and_only_inside_fixture(self):
  path=self.base/'actual-fixture.img'
  result=setup.allocate_image(path,32*1024**2)
  self.assertRegex(result,setup.UUID.pattern);self.assertEqual(subprocess.check_output(['blkid','-s','TYPE','-o','value',str(path)],text=True).strip(),'ext4')
if __name__=='__main__':unittest.main()
