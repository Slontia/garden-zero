#!/usr/bin/env python3
import sys
sys.dont_write_bytecode=True
import json,os,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lib'))
from nas_paths import config_path
class Tests(unittest.TestCase):
 def test_precedence_and_no_checkout_fallback(self):
  with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'XDG_CONFIG_HOME':tmp},clear=True):
   p=Path(tmp)/'garden-zero/default-instance';p.parent.mkdir();p.write_text('/instances/default/config/config.json\n')
   self.assertEqual(str(config_path(ROOT/'lib/nasctl.py')),'/instances/default/config/config.json')
   self.assertEqual(str(config_path('/instances/installed/installed/nasctl.py')),'/instances/installed/config/config.json')
   with patch.dict(os.environ,{'NAS_HOST_CONFIG':'/explicit/config.json'}):self.assertEqual(str(config_path('/any/installed/nasctl.py')),'/explicit/config.json')
   p.unlink();self.assertEqual(config_path(ROOT/'lib/nasctl.py'),Path(tmp)/'garden-zero/unconfigured.json')
 def test_selection_validates_checkout_and_preserves_previous_on_failure(self):
  with tempfile.TemporaryDirectory() as tmp:
   base=Path(tmp);host=base/'runtime';p=host/'config/config.json';p.parent.mkdir(parents=True)
   p.write_text(json.dumps({'root':str(ROOT),'host':str(host)}))
   env=dict(os.environ,XDG_CONFIG_HOME=str(base/'settings'))
   cmd=['bash',str(ROOT/'bin/garden'),'use',str(p)]
   result=subprocess.run(cmd,env=env,capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stderr)
   pointer=base/'settings/garden-zero/default-instance';before=pointer.read_bytes()
   p.write_text(json.dumps({'root':'/another-checkout','host':str(host)}))
   self.assertNotEqual(subprocess.run(cmd,env=env,capture_output=True).returncode,0)
   self.assertEqual(pointer.read_bytes(),before)
if __name__=='__main__':unittest.main()
