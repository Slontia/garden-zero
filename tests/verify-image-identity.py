#!/usr/bin/env python3
"""Cross-store image identities must not weaken immutable artifact checks."""
import sys
sys.dont_write_bytecode = True
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from nas_images import locked_identity


class Tests(unittest.TestCase):
    def setUp(self):
        self.digest = 'sha256:' + 'a' * 64
        self.ref = 'registry.invalid/example@' + self.digest
        self.lock = {'image': self.ref, 'id': self.digest, 'architecture': 'amd64'}

    def test_manifest_id_store(self):
        self.assertEqual(locked_identity({'Id': self.digest, 'Architecture': 'amd64'}, self.lock), self.digest)

    def test_config_id_store_requires_verified_manifest(self):
        info = {'Id': 'sha256:' + 'b' * 64, 'Architecture': 'amd64', 'RepoDigests': [self.ref]}
        self.assertEqual(locked_identity(info, self.lock), self.digest)
        info['RepoDigests'] = []
        with self.assertRaises(RuntimeError): locked_identity(info, self.lock)

    def test_other_artifact_and_wrong_architecture_refused(self):
        info = {'Id': 'sha256:' + 'b' * 64, 'Architecture': 'amd64', 'RepoDigests': ['other@sha256:' + 'c' * 64]}
        with self.assertRaises(RuntimeError): locked_identity(info, self.lock)
        info.update(Id=self.digest, Architecture='arm64', RepoDigests=[self.ref])
        with self.assertRaises(RuntimeError): locked_identity(info, self.lock)


if __name__ == '__main__': unittest.main()
