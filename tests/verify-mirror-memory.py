#!/usr/bin/env python3
"""Memory-pressure read fallback preserves hashes and does not hide disk faults."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import errno
import hashlib
import os
import tempfile
import unittest
from unittest.mock import patch
import nas_mirror


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'payload'
        self.data = bytes(range(256)) * 9000
        self.path.write_bytes(self.data)

    def test_fallback_after_partial_progress_does_not_skip_bytes(self):
        read = os.read; calls = 0
        def constrained(fd, size):
            nonlocal calls
            calls += 1
            if calls > 1 and size > 16384:
                if calls == 2: read(fd, 123)  # Defensive rewind even if position advanced.
                raise OSError(errno.ENOMEM, 'fixture allocation failure')
            return read(fd, size)
        with patch.object(nas_mirror.os, 'read', side_effect=constrained):
            actual = nas_mirror.digest_file(self.path)
        self.assertEqual(actual, hashlib.sha256(self.data).hexdigest())

    def test_persistent_allocation_failure_is_bounded(self):
        with patch.object(nas_mirror.os, 'read', side_effect=OSError(errno.ENOMEM, 'fixture')) as read:
            with self.assertRaises(OSError): nas_mirror.digest_file(self.path)
        self.assertLessEqual(read.call_count, 5)

    def test_io_fault_is_not_retried_or_hidden(self):
        with patch.object(nas_mirror.os, 'read', side_effect=OSError(errno.EIO, 'fixture')) as read:
            with self.assertRaises(OSError) as caught: nas_mirror.digest_file(self.path)
        self.assertEqual(caught.exception.errno, errno.EIO)
        self.assertEqual(read.call_count, 1)


if __name__ == '__main__': unittest.main()
