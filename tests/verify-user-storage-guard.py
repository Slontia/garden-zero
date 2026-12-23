#!/usr/bin/env python3
"""Bounded user-visible storage incident evidence, without a live daemon."""
import sys
sys.dont_write_bytecode = True
import json
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from nas_user_guard import scan, scan_retained, LIMIT


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'database.log'
        self.path.write_text('')

    def test_concurrent_checks_serialize_cursor_transaction(self):
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        import time
        import nas_user_guard
        (Path(self.tmp.name) / 'state').mkdir()
        active = 0
        peak = 0
        def check(config):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            time.sleep(.01)
            active -= 1
        with patch.object(nas_user_guard, '_check', side_effect=check):
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(nas_user_guard.check, [{'host': self.tmp.name}] * 24))
        self.assertEqual(peak, 1)

    def append(self, text):
        with self.path.open('a') as stream:
            stream.write(json.dumps({'log': text}) + '\n')

    def test_incremental_scan_and_storage_fault(self):
        self.append('database system is ready')
        cursor, fault = scan(self.path, {})
        self.assertIsNone(fault)
        self.assertEqual(scan(self.path, cursor), (cursor, None))
        self.append('could not write block: Input/output error')
        new, fault = scan(self.path, cursor)
        self.assertTrue(fault)
        self.assertEqual(new, cursor)

    def test_partial_line_is_revisited(self):
        self.path.write_text('{"log": "PANIC:')
        cursor, fault = scan(self.path, {})
        self.assertEqual(cursor['offset'], 0)
        with self.path.open('a') as stream: stream.write(' storage error"}\n')
        self.assertTrue(scan(self.path, cursor)[1])

    def test_rotation_and_truncation_never_silently_skip(self):
        self.append('ready'); cursor, _ = scan(self.path, {})
        self.path.rename(self.path.with_suffix('.old'))
        self.path.touch()
        with self.assertRaisesRegex(RuntimeError, 'continuity'): scan(self.path, cursor)
        self.append('ready'); cursor, _ = scan(self.path, {})
        self.path.write_text('')
        with self.assertRaisesRegex(RuntimeError, 'continuity'): scan(self.path, cursor)

    def test_oversized_log_requires_review(self):
        self.path.write_bytes(b'x' * (LIMIT + 1))
        with self.assertRaisesRegex(RuntimeError, 'budget'): scan(self.path, {})

    def test_symlink_refused(self):
        link = self.path.with_suffix('.link'); link.symlink_to(self.path)
        with self.assertRaisesRegex(RuntimeError, 'Linked'): scan(link, {})

    def rotate(self):
        self.path.rename(Path(str(self.path) + '.1'))
        self.path.touch()

    def test_normal_rotation_keeps_unread_tail_and_advances(self):
        self.append('ready'); cursor, _ = scan_retained(self.path, {})
        self.append('normal checkpoint'); self.rotate(); self.append('new log')
        current, fault = scan_retained(self.path, cursor)
        self.assertIsNone(fault)
        self.assertEqual(current, scan(self.path, {})[0])

    def test_fault_in_retained_unread_tail_is_not_skipped(self):
        self.append('ready'); cursor, _ = scan_retained(self.path, {})
        self.append('could not fsync'); self.rotate(); self.append('ready again')
        current, fault = scan_retained(self.path, cursor)
        self.assertTrue(fault)
        self.assertEqual(current, cursor)

    def test_missing_intermediate_rotation_is_a_gap(self):
        self.append('ready'); cursor, _ = scan_retained(self.path, {})
        self.path.rename(Path(str(self.path) + '.2')); self.path.touch()
        with self.assertRaisesRegex(RuntimeError, 'generation gap'):
            scan_retained(self.path, cursor)

    def test_initial_cursor_cannot_ignore_already_rotated_logs(self):
        self.append('old'); self.rotate()
        with self.assertRaisesRegex(RuntimeError, 'audited initial cursor'):
            scan_retained(self.path, {})

    def test_incomplete_retained_line_is_not_discarded(self):
        self.append('ready'); cursor, _ = scan_retained(self.path, {})
        with self.path.open('a') as f: f.write('{"log":"unfinished')
        self.rotate()
        with self.assertRaisesRegex(RuntimeError, 'Incomplete retained'):
            scan_retained(self.path, cursor)

    def test_two_retained_generations_are_read_in_order(self):
        self.append('ready'); cursor, _ = scan_retained(self.path, {})
        self.append('first tail'); self.rotate()
        Path(str(self.path) + '.1').rename(Path(str(self.path) + '.2'))
        self.append('middle log'); self.rotate(); self.append('current log')
        current, fault = scan_retained(self.path, cursor)
        self.assertIsNone(fault)
        self.assertEqual(current, scan(self.path, {})[0])

    def test_scan_budget_applies_across_generations(self):
        self.append('ready'); cursor, _ = scan_retained(self.path, {})
        self.append('x' * (LIMIT * 3 // 4)); self.rotate()
        self.append('y' * (LIMIT // 2))
        with self.assertRaisesRegex(RuntimeError, 'budget'):
            scan_retained(self.path, cursor)


if __name__ == '__main__': unittest.main()
