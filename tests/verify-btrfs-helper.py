#!/usr/bin/env python3
"""Privilege-boundary fixtures. No production registrations or storage changes."""
import sys
sys.dont_write_bytecode = True
import importlib.util
import os
import tempfile
import time
import unittest
import stat
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('helper', Path(__file__).resolve().parents[1] / 'privileged/btrfs-helper.py')
helper = importlib.util.module_from_spec(spec); spec.loader.exec_module(helper)


class Tests(unittest.TestCase):
    def test_resources_resolve_registered_mounted_filesystem_not_subvolume_path(self):
        capability=object.__new__(helper.Capability)
        fs='11111111-2222-3333-4444-555555555555'
        capability.row={'filesystem_uuid':fs};capability.source_path='/proc/self/fd/123'
        text='Label: fixture  uuid: '+fs+'\n  devid 1 size 100 used 10 path /dev/fixture2\n'
        def resolve(path):
            return Path('/sys/devices/mock/block/fixture/fixture2') if str(path)=='/sys/class/block/fixture2' else path
        with patch.object(capability,'run',return_value=SimpleNamespace(stdout=text)) as run,patch.object(Path,'resolve',resolve),patch.object(Path,'stat',return_value=SimpleNamespace(st_mode=stat.S_IFBLK)),patch.object(Path,'exists',return_value=True):
            self.assertEqual(capability.operation('resources'),{'io_devices':['/dev/fixture']})
        run.assert_called_once_with(['filesystem','show','--raw','--mounted',fs])

    def test_resources_reject_different_filesystem_before_device_access(self):
        capability=object.__new__(helper.Capability)
        capability.row={'filesystem_uuid':'11111111-2222-3333-4444-555555555555'}
        with patch.object(capability,'run',return_value=SimpleNamespace(stdout='Label: other uuid: aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')),self.assertRaisesRegex(RuntimeError,'identity changed'):
            capability.operation('resources')

    def test_checkpoint_identifiers_cannot_be_paths(self):
        for value in ('../source', 'x', '', None, 'a' * 31, 'a' * 33, 'a' * 31 + '/'):
            with self.subTest(value=value), self.assertRaises(RuntimeError): helper.identifier(value)
        self.assertEqual(helper.identifier('a' * 32), 'a' * 32)

    def test_registry_instance_cannot_be_path(self):
        for value in ('../root', '/etc/passwd', 'a.json', 'a\n', ''):
            with self.assertRaises(RuntimeError): helper.registration(value, 1000)

    def test_symlink_in_directory_chain_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / 'link'; link.symlink_to(tmp)
            with self.assertRaises(OSError):
                with helper.directory(link): pass

    def test_pinned_descriptor_survives_path_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'; source.mkdir()
            with helper.directory(source) as fd:
                previous = os.fstat(fd).st_ino
                source.rename(Path(tmp) / 'moved'); source.mkdir()
                self.assertEqual(os.fstat(fd).st_ino, previous)
                self.assertNotEqual(source.stat().st_ino, previous)

    def test_registry_cannot_live_under_user_writable_parent(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError):
            with helper.directory(tmp, protected=True): pass

    def test_stream_eof_cancels_only_its_child(self):
        capability = object.__new__(helper.Capability); capability.fds = ()
        # A pipe with no writer accurately models a disconnected caller.
        read, write = os.pipe(); os.close(write)
        saved = os.dup(0)
        try:
            os.dup2(read, 0); start = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, 'disconnected'):
                capability.stream([sys.executable, '-c', 'import time; time.sleep(60)'])
            self.assertLess(time.monotonic() - start, 8)
        finally:
            os.dup2(saved, 0); os.close(saved); os.close(read)


if __name__ == '__main__': unittest.main()
