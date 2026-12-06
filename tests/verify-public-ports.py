#!/usr/bin/env python3
"""Ingress metadata must never silently change daemon bindings."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import unittest
from nas_ports import advertised, configured


class Tests(unittest.TestCase):
    def test_external_metadata_leaves_actual_ports_unchanged(self):
        c = {'ports': {'smb': 1445}, 'network_listeners': {'public_ports': {'smb': 445}}}
        self.assertEqual(advertised(c)['smb'], 445)
        self.assertEqual(configured(c)['smb'], 1445)
        self.assertEqual(c['ports'], {'smb': 1445})

    def test_no_override_preserves_existing_endpoints(self):
        self.assertEqual(advertised({}), configured({}))

    def test_unknown_web_and_invalid_ports_are_refused(self):
        for value in ({'unknown': 445}, {'meta': 443}, {'smb': True}, {'smb': 0}, {'git': 65536}, []):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                advertised({'network_listeners': {'public_ports': value}})

    def test_colliding_external_tcp_ports_are_refused(self):
        with self.assertRaises(RuntimeError):
            advertised({'network_listeners': {'public_ports': {'smb': 2222}}})


if __name__ == '__main__': unittest.main()
