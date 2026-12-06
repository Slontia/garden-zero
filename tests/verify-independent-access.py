#!/usr/bin/env python3
"""Standalone daemon safety using private fixtures; never touches host networking."""
import sys
sys.dont_write_bytecode=True
import importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('private_network',Path(__file__).resolve().parents[1]/'integrations/tailscale/start.py')
network=importlib.util.module_from_spec(spec);spec.loader.exec_module(network)
class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.state=self.root/'identity';self.state.mkdir();self.socket=self.root/'socket'
  self.env=self.root/'private.env';self.env.write_text('TAILSCALE_IMAGE=example/image@sha256:'+'f'*64+'\nTAILSCALE_STATE='+str(self.state)+'\nTAILSCALE_SOCKET_DIR='+str(self.socket)+'\n')
 def test_socket_can_be_recreated_without_reinitializing_identity(self):
  marker=self.state/'existing-key';marker.write_text('fixture')
  network.environment(self.env)
  self.assertTrue(self.socket.is_dir());self.assertEqual(marker.read_text(),'fixture')
 def test_tag_or_shell_interpolation_refused(self):
  original=self.env.read_text()
  for image in ('example/image:latest','$TOKEN'):
   self.env.write_text(original.replace('example/image@sha256:'+'f'*64,image))
   with self.assertRaises(RuntimeError):network.environment(self.env)
 def test_duplicate_state_owner_is_refused_before_compose(self):
  row={'Config':{'Labels':{'com.docker.compose.project':'other'}},'Mounts':[{'Source':str(self.state)}]}
  with patch.object(Path,'is_char_device',return_value=True),patch.object(network.subprocess,'run') as run,patch.object(network.subprocess,'check_output',side_effect=['other-container',json.dumps([row])]):
   with self.assertRaisesRegex(RuntimeError,'another running container'):network.start(self.env)
  self.assertEqual(len(run.call_args_list),1);self.assertIn('info',run.call_args.args[0])
 def test_state_link_is_refused(self):
  alias=self.root/'linked';alias.symlink_to(self.state,target_is_directory=True)
  self.env.write_text(self.env.read_text().replace(str(self.state),str(alias)))
  with self.assertRaises(RuntimeError):network.environment(self.env)
if __name__=='__main__':unittest.main()
