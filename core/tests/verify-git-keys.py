#!/usr/bin/env python3
"""Public-key lifecycle fixtures, no production keys or SSH accounts."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import unittest,tempfile,subprocess,contextlib
from unittest.mock import patch
import nas_git as git
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);(self.root/'state/git').mkdir(parents=True);self.file=self.root/'state/git/authorized_keys';self.file.write_text('');self.c={'host':str(self.root)}
  key=self.root/'client';subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-C','fixture-device','-f',str(key)],check=True);self.key=key.with_suffix('.pub').read_text()
  for target,value in [('nasctl.application_lock',contextlib.nullcontext()),('nasctl.audit',None)]:
   p=patch(target,return_value=value);p.start();self.addCleanup(p.stop)
 def test_public_fingerprint_and_label(self):
  parsed=git.parse(self.key,validate=True);self.assertEqual(parsed['name'],'fixture-device');self.assertTrue(parsed['fingerprint'].startswith('SHA256:'))
  output=subprocess.check_output(['ssh-keygen','-lf',str(self.root/'client.pub'),'-E','sha256'],text=True);self.assertIn(parsed['fingerprint'],output)
 def test_private_keys_options_and_multiline_are_rejected(self):
  for value in ((self.root/'client').read_text(),'command="shell" '+self.key,self.key+'\n'+self.key,'ssh-ed25519 invalid', 'ssh-rsa AAAA'):
   with self.subTest(value=value[:20]),self.assertRaises(RuntimeError):git.parse(value,validate=True)
  self.assertEqual(self.file.read_text(),'')
 def test_add_deduplicate_and_remove_without_restarting_service(self):
  with patch.object(git,'runtime',return_value=True) as runtime:
   r=git.change(self.c,'git-key-add',self.key);self.assertEqual(r['state'],'active');self.assertEqual(len(git.summary(self.c)['keys']),1)
   self.assertEqual(git.change(self.c,'git-key-add',self.key)['state'],'unchanged');self.assertEqual(runtime.call_count,1)
   git.change(self.c,'git-key-remove',r['fingerprint']);self.assertEqual(self.file.read_text(),'')
 def test_stopped_service_is_not_started(self):
  with patch('nasctl.inventory',return_value=[]),patch('nas_git.subprocess.run') as run:
   self.assertFalse(git.runtime(self.c,self.key));run.assert_not_called()
 def test_runtime_failure_rolls_back_persisted_keys(self):
  self.file.write_text('# preserve manual configuration\n')
  with patch.object(git,'runtime',side_effect=[RuntimeError('offline'),False]):
   with self.assertRaisesRegex(RuntimeError,'offline'):git.change(self.c,'git-key-add',self.key)
  self.assertEqual(self.file.read_text(),'# preserve manual configuration\n')
 def test_existing_restricted_entries_are_preserved(self):
  original='from="127.0.0.1" '+self.key;self.file.write_text(original)
  with patch.object(git,'runtime',return_value=False):git.change(self.c,'git-key-add',self.key)
  self.assertIn(original.strip(),self.file.read_text());self.assertEqual(git.summary(self.c)['unmanaged_keys'],1)
 def test_linked_state_cannot_modify_host_ssh_keys(self):
  original=self.root/'host-keys';original.write_text('untouched');self.file.unlink();self.file.symlink_to(original)
  with self.assertRaises(RuntimeError):git.read(self.c)
  self.assertEqual(original.read_text(),'untouched')
if __name__=='__main__':unittest.main()
