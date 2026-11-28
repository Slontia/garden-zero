#!/usr/bin/env python3
"""Bounded cloud diagnostics retain recent failures without unbounded NAS disk use."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import tempfile,unittest,json
from unittest.mock import patch
import nas_cloud as cloud
class Tests(unittest.TestCase):
 def test_rotation_is_bounded_and_latest_diagnostic_is_retained(self):
  with tempfile.TemporaryDirectory() as directory,patch.object(cloud,'EVENT_LIMIT',1024):
   root=Path(directory);c={'host':directory}
   for n in range(100):cloud.event(c,'fixture-failure','fixture',diagnostic='x'*100,index=n)
   paths=list((root/'logs').glob('cloud-events.jsonl*'));self.assertLessEqual(len(paths),3)
   self.assertTrue(all(p.stat().st_size<=1024 for p in paths));last=json.loads((root/'logs/cloud-events.jsonl').read_text().splitlines()[-1]);self.assertEqual(last['index'],99)
 def test_linked_log_is_never_overwritten(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);(root/'logs').mkdir();keep=root/'keep';keep.write_text('preserve');(root/'logs/cloud-events.jsonl').symlink_to(keep)
   with self.assertRaises(RuntimeError):cloud.event({'host':directory},'fixture-failure')
   self.assertEqual(keep.read_text(),'preserve')
if __name__=='__main__':unittest.main()
