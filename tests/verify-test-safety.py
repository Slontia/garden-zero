#!/usr/bin/env python3
"""Verify the unit runner's accident guard rejects host side effects before execution."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]

class Tests(unittest.TestCase):
 def refused(self,code,reason):
  env={**os.environ,'GARDEN_TEST_ISOLATED':'1','PYTHONPATH':str(ROOT/'tests/safety')}
  result=subprocess.run([sys.executable,'-B','-c',code],env=env,capture_output=True,text=True,timeout=10)
  self.assertNotEqual(result.returncode,0)
  self.assertIn(reason,result.stderr)
 def test_docker_invocation_is_rejected(self):
  self.refused("import subprocess;subprocess.run(['/usr/bin/docker','ps'])",'external command: docker')
 def test_host_runtime_write_is_rejected(self):
  self.refused("open('/run/nas/isolated-test-must-not-exist','w')",'write outside temporary storage')
 def test_host_docker_socket_is_rejected(self):
  self.refused("import socket;s=socket.socket(socket.AF_UNIX);s.connect('/var/run/docker.sock')",'host socket access')
 def test_external_connection_is_rejected(self):
  self.refused("import socket;s=socket.socket();s.connect(('192.0.2.1',443))",'external network access')

if __name__=='__main__':unittest.main()
