#!/usr/bin/env python3
"""Cancellation before first producer output; only uniquely spawned fixture processes."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import time,unittest
from nas_btrfs_stream import ProcessStream
class Tests(unittest.TestCase):
 def test_cancel_silent_producer_before_first_byte(self):
  start=time.monotonic()
  def check():
   if time.monotonic()-start>.2:raise InterruptedError('fixture cancel')
  producer=ProcessStream([sys.executable,'-c','import time; time.sleep(30)'],check=check)
  with self.assertRaises(InterruptedError):
   with producer:producer.read(1024)
  self.assertLess(time.monotonic()-start,3);self.assertIsNotNone(producer.process.poll())
 def test_short_reads_preserve_complete_stream(self):
  with ProcessStream([sys.executable,'-c',"import os,time; os.write(1,b'first'); time.sleep(.1); os.write(1,b'second')"]) as producer:
   parts=[]
   while block:=producer.read(1024):parts.append(block)
   producer.finish()
  self.assertEqual(b''.join(parts),b'firstsecond')
 def test_failed_process_cannot_finish_successfully(self):
  with ProcessStream([sys.executable,'-c','raise SystemExit(7)']) as producer:
   self.assertEqual(producer.read(1024),b'')
   with self.assertRaises(RuntimeError):producer.finish()
if __name__=='__main__':unittest.main()
