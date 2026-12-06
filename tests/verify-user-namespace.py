#!/usr/bin/env python3
"""Ownership mappings are explicit, invertible and checked before user-mode work."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import unittest
import stat
import struct
from types import SimpleNamespace
from unittest.mock import patch
import nas_namespace as ns


class Tests(unittest.TestCase):
    def setUp(self):
        self.rows = [[0, 1000, 1], [1, 100000, 65536]]
        self.profile = {'format': 1, 'uid_map': self.rows, 'gid_map': self.rows}

    def test_mapping_and_inverse_keep_container_identities(self):
        for inner, outer in [(0, 1000), (999, 100998), (1000, 100999), (65536, 165535)]:
            self.assertEqual(ns.mapped(inner, self.rows), outer)
            self.assertEqual(ns.mapped(outer, self.rows, inverse=True), inner)
        with self.assertRaises(RuntimeError): ns.mapped(65537, self.rows)
        with self.assertRaises(RuntimeError): ns.mapped(0, self.rows, inverse=True)

    def test_overlaps_invalid_and_empty_maps_are_refused(self):
        for text in ('', '0 1000 0', '0 1000 2\n1 100000 10',
                     '0 1000 1\n1 1000 10', '-1 1000 1', '0 4294967295 1'):
            with self.subTest(text=text), self.assertRaises(RuntimeError): ns.parse(text)

    def test_host_root_cannot_be_recorded_as_rootless(self):
        with self.assertRaisesRegex(RuntimeError, 'host root'):
            ns.validate({**self.profile, 'uid_map': [[0, 0, 65536]]})

    def test_malformed_authenticated_metadata_is_still_refused(self):
        for bad in ([[0, 1000, True]], [[0, '1000', 1]], [[0, 1000]]):
            with self.assertRaises(RuntimeError): ns.validate({**self.profile, 'uid_map': bad})

    def test_changed_mapping_needs_explicit_migration(self):
        c = {'execution': {'uid': 1000, 'namespace': self.profile}}
        with patch.object(ns, 'inspect', return_value=self.profile): self.assertEqual(ns.verify(c), self.profile)
        changed = {**self.profile, 'uid_map': [[0, 1000, 1], [1, 200000, 65536]]}
        with patch.object(ns, 'inspect', return_value=changed):
            with self.assertRaisesRegex(RuntimeError, 'migration'): ns.verify(c)

    def test_missing_record_is_not_silently_adopted(self):
        with patch.object(ns, 'inspect') as inspect:
            with self.assertRaisesRegex(RuntimeError, 'not registered'):
                ns.verify({'execution': {'uid': 1000}})
        inspect.assert_not_called()

    def test_reads_mapping_from_authenticated_socket_peer(self):
        def content(path):
            if path.name == 'stat': return '1234 (dockerd fixture) S ' + '0 ' * 18 + '999'
            return '0 1000 1\n1 100000 65536\n'
        with patch.object(ns.Path, 'is_symlink', return_value=False), \
             patch.object(ns.Path, 'stat', return_value=SimpleNamespace(st_uid=1000, st_mode=stat.S_IFSOCK)), \
             patch.object(ns.Path, 'read_text', content), patch.object(ns.socket, 'socket') as socket:
            connection = socket.return_value.__enter__.return_value
            connection.getsockopt.return_value = struct.pack('3i', 1234, 1000, 1000)
            self.assertEqual(ns.inspect(1000), self.profile)
            connection.getsockopt.return_value = struct.pack('3i', 1234, 0, 0)
            with self.assertRaisesRegex(RuntimeError, 'peer identity'): ns.inspect(1000)

    def test_missing_endpoint_is_availability_not_identity_failure(self):
        with patch.object(ns.Path, 'is_symlink', return_value=False), \
             patch.object(ns.Path, 'stat', side_effect=FileNotFoundError):
            with self.assertRaises(ns.DaemonUnavailable): ns.inspect(1000)

    def test_process_exit_is_availability_not_corrupt_metadata(self):
        with patch.object(ns.Path, 'is_symlink', return_value=False), \
             patch.object(ns.Path, 'stat', return_value=SimpleNamespace(st_uid=1000, st_mode=stat.S_IFSOCK)), \
             patch.object(ns.Path, 'read_text', side_effect=FileNotFoundError), \
             patch.object(ns.socket, 'socket') as socket:
            socket.return_value.__enter__.return_value.getsockopt.return_value = struct.pack('3i', 1234, 1000, 1000)
            with self.assertRaises(ns.DaemonUnavailable): ns.inspect(1000)

    def test_restore_chain_rejects_invalid_ownership_before_receiving(self):
        from nas_stream_restore import chain
        from nas_stream import IntegrityError
        producer = {'posix_namespace': {**self.profile, 'uid_map': [[0, 0, 65536]]}}
        repo = SimpleNamespace(manifest=lambda commit: {'id': commit, 'resource': 'data',
                              'sequence': 1, 'parent': None, 'producer': producer})
        with self.assertRaises(IntegrityError): chain(repo, 'a' * 32, resource='data')


if __name__ == '__main__': unittest.main()
