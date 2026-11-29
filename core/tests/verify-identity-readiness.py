#!/usr/bin/env python3
"""No containers or certificates changed: delayed-network certificate prerequisites."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import json,subprocess,unittest
from unittest.mock import patch
import importlib.util
spec=importlib.util.spec_from_file_location('standalone_network',Path(__file__).resolve().parents[1]/'integrations/tailscale/start.py');network=importlib.util.module_from_spec(spec);spec.loader.exec_module(network)

class Tests(unittest.TestCase):
 def test_waits_for_connection_not_just_socket(self):
  values=[{'BackendState':'Starting'},{'BackendState':'Running','Self':{'DNSName':'fixture.ts.net.','TailscaleIPs':['100.64.0.1']}}]
  with patch.object(network.time,'sleep'):
   self.assertEqual(network.wait_status(lambda:values.pop(0))['dns'],'fixture.ts.net')
 def test_no_identity_cannot_report_ready(self):
  with patch.object(network.time,'sleep'),patch.object(network.time,'monotonic',side_effect=[0,0,2]):
   with self.assertRaisesRegex(RuntimeError,'timed out'):network.wait_status(lambda:{'BackendState':'Running'},timeout=1)
 def test_authorization_required_is_explicit(self):
  with self.assertRaisesRegex(RuntimeError,'authorization'):network.wait_status(lambda:{'BackendState':'NeedsLogin'})
 def test_external_nas_never_issues_a_certificate(self):
  import nas_sso
  c={'remote_access':{'provider':'external','origins':{'meta':'https://host.example','immich':'https://photos.example','knowledge':'https://notes.example'}}}
  with patch('subprocess.run',side_effect=AssertionError('Unexpected network management')):
   self.assertEqual(nas_sso.validate_ingress(c)['state'],'external')

if __name__=='__main__':unittest.main()
