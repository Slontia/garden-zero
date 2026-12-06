#!/usr/bin/env python3
"""Storage capabilities and optional backup isolation; only temporary directories."""
import sys
sys.dont_write_bytecode = True
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'lib'))
import nas_user_storage as storage
import nas_storage
import nas_native_config as backup
import nas_host_platform as platform
import nas_cloud
spec=importlib.util.spec_from_file_location('initializer',ROOT/'lib/initialize-user.py')
setup=importlib.util.module_from_spec(spec);spec.loader.exec_module(setup)

class Tests(unittest.TestCase):
    def test_basic_modules_import_without_optional_backup_dependencies(self):
        import subprocess
        code = """
import sys, importlib.abc
class DenyOptional(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('cryptography', 'psycopg2'):
            raise ImportError('optional dependency not installed: ' + fullname)
sys.meta_path.insert(0, DenyOptional())
import nasctl, nas_continuous, nas_cloud, nas_native_cleanup, nas_user_storage
from nas_native_config import availability
assert not availability({'cloud_backup_engine':'disabled'})['available']
"""
        result=subprocess.run([sys.executable,'-B','-c',code],cwd=ROOT/'lib',capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_junction_check_supports_linux_python_before_312(self):
        from nas_paths import is_junction
        from nas_mirror import unsafe
        class OlderPath: pass
        with patch('nas_paths.os.name', 'posix'):
            self.assertFalse(is_junction(OlderPath()))
        with patch('nas_paths.os.name', 'nt'):
            with self.assertRaisesRegex(RuntimeError, 'junction'): is_junction(OlderPath())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'link';path.symlink_to(Path(tmp)/'missing')
            self.assertTrue(unsafe(path))

    def config(self, path, filesystem='ext4'):
        return {'data':str(path),'data_storage':{'driver':'directory','filesystem':filesystem,
                'uuid':'fixture','inode':path.stat().st_ino,'owner_uid':os.geteuid()}}

    def test_plan_chooses_capabilities_without_application_or_os_branch(self):
        from types import SimpleNamespace
        for fs in ('ext4','xfs','btrfs'):
            with self.subTest(fs=fs), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                with patch.object(setup,'filesystem',return_value={'fstype':fs,'uuid':'fixture'}), patch.object(setup,'verify_daemon'), patch.object(setup,'unit_directory',return_value=root/'units'), patch.object(setup,'runtime_dir',return_value=root/'run'), patch.object(setup.subprocess,'check_output',return_value=''), patch.object(setup.socket,'socket'), patch.object(setup.shutil,'disk_usage',return_value=SimpleNamespace(free=100*1024**3)), patch.object(setup.shutil,'which',return_value='/fixture/btrfs'):
                    c=setup.plan('fixture',str(root/'pool'),str(root/'host'))
                self.assertEqual(c['data_storage']['driver'],'btrfs-path' if fs=='btrfs' else 'directory')
                self.assertEqual(c['cloud_backup_engine'],'btrfs-v1' if fs=='btrfs' else 'disabled')
                self.assertEqual(c['autostart'],['meta','postgres'])
                self.assertEqual(list(root.iterdir()),[])

    def test_directory_identity_guards_and_no_host_mount(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'data';path.mkdir();c=self.config(path)
            with patch.object(storage,'filesystem',return_value={'fstype':'ext4','uuid':'fixture'}), patch.object(storage,'subvolume',side_effect=AssertionError('no Btrfs ioctl')), patch.object(nas_storage.subprocess,'run') as run:
                self.assertTrue(nas_storage.configured(c))
                nas_storage.mount_data(c);nas_storage.unmount_data(c)
                run.assert_not_called()
                old=Path(tmp)/'old';path.rename(old);path.mkdir()
                with self.assertRaisesRegex(RuntimeError,'identity'): storage.verify_data(c)
                c['data_storage']['inode']=path.stat().st_ino
                with patch.object(storage,'filesystem',return_value={'fstype':'ext4','uuid':'wrong'}):
                    with self.assertRaisesRegex(RuntimeError,'identity'):storage.verify_data(c)
                c['data_storage']['owner_uid']=os.geteuid()+1
                with self.assertRaisesRegex(RuntimeError,'owner'):storage.verify_data(c)

    def test_xfs_uses_directory_guard_btrfs_keeps_subvolume_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp);c=self.config(path,'xfs')
            with patch.object(storage,'filesystem',return_value={'fstype':'xfs','uuid':'fixture'}):
                storage.verify_data(c)
            c['data_storage']={'driver':'btrfs-path','uuid':'fixture','subvolume_uuid':'sub'}
            with patch.object(storage,'filesystem',return_value={'fstype':'btrfs','uuid':'fixture'}), patch.object(storage,'subvolume',return_value={'UUID':'wrong'}):
                with self.assertRaisesRegex(RuntimeError,'subvolume'):storage.verify_data(c)

    def test_disabled_cloud_has_no_fallback_or_authorization(self):
        c={'cloud_backup_engine':'disabled'}
        self.assertFalse(backup.enabled(c));self.assertFalse(backup.availability(c)['available'])
        with patch.object(nas_cloud,'targets') as targets:
            with self.assertRaises(RuntimeError):nas_cloud.start_backup(c)
            targets.assert_not_called()
        with self.assertRaises(RuntimeError):nas_cloud.action(c,{'action':'cloud-authorize'})
        with self.assertRaises(RuntimeError):backup.enabled({'cloud_backup_engine':'typo'})
        self.assertTrue(backup.availability({'cloud_backup_engine':'restic-online'})['available'])

    def test_package_profile_is_separate_from_filesystem_capabilities(self):
        for version in ('9','10'):
            host=platform.profile({'ID':'centos','NAME':'CentOS Stream','VERSION_ID':version})
            self.assertEqual(host['manager'],'dnf')
            self.assertNotIn('btrfs-progs',platform.packages(host,'xfs'))
            self.assertIn('btrfs-progs',platform.packages(host,'btrfs'))
        with self.assertRaises(RuntimeError):platform.profile({'ID':'centos','VERSION_ID':'7'})

    def test_real_linux_directory_initialization_preserves_guards(self):
        with tempfile.TemporaryDirectory(prefix='.garden-ext4-fixture-', dir=Path.home()) as tmp:
            root=Path(tmp)
            row=storage.filesystem(root)
            if row['fstype'] not in ('ext4','xfs'):self.skipTest('real ext4/XFS fixture required')
            pool=root/'pool';pool.mkdir();host=root/'runtime';db=host/'databases';data=pool/'fixture/data'
            c={'host':str(host),'data':str(data),'mount':str(db),
               'data_storage':{'driver':'directory','filesystem':row['fstype'],'uuid':row['uuid'],'mount':str(pool),'state':str(pool/'fixture/backup-state')},
               'database_storage':{'driver':'directory','path':str(db)}}
            with patch.object(setup,'runtime_dir',return_value=root/'run'), patch.object(setup,'control_dir',return_value=root/'run/control'), patch.object(setup,'subvolume',side_effect=AssertionError('no Btrfs required')):
                config=setup.initialize(c,'fixture-password-only')
            loaded=json.loads(config.read_text())
            storage.verify_data(loaded);storage.verify_database(loaded)
            self.assertTrue((host/'state/initialization-completed').is_file())
            (data/'user-note').write_text('preserved')
            with self.assertRaises(RuntimeError):setup.initialize(c,'replacement-password')
            self.assertEqual((data/'user-note').read_text(),'preserved')

if __name__=='__main__':unittest.main()
