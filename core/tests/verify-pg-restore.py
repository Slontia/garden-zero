#!/usr/bin/env python3
"""Bounded PostgreSQL archive recovery with encrypted synthetic TAR, no DB or cloud."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import io,os,tarfile,tempfile,unittest
from nas_stream import Repository,Journal,Missing,IntegrityError,encode
from nas_pg_restore import Reader,extract_base,prepare_database
class Store:
 def __init__(self):self.objects={}
 def empty(self):return not self.objects
 def put(self,name,value):self.objects[name]=value
 def get(self,name,limit):
  if name not in self.objects:raise Missing(name)
  assert len(self.objects[name])<=limit;return self.objects[name]
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.repo=Repository(Store(),b'public-pg-restore-fixture-password',initialize=True);self.journal=Journal(self.root/'journal.sqlite');self.addCleanup(self.journal.close)
 def archive(self,name='PG_VERSION',kind=tarfile.REGTYPE):
  data=io.BytesIO()
  with tarfile.open(fileobj=data,mode='w') as archive:
   info=tarfile.TarInfo(name);info.type=kind;info.mode=0o600;payload=b'14\n';info.size=len(payload) if kind==tarfile.REGTYPE else 0;info.linkname='/outside';archive.addfile(info,io.BytesIO(payload) if info.size else None)
  return self.repo.upload('database','a'*32,io.BytesIO(data.getvalue()),self.journal,producer={'kind':'postgres-base','system':'fixture','timeline':1},chunk_size=1024)
 def stage(self):
  path=self.root/'stage';path.mkdir();return path
 def test_streamed_archive_extracts_without_whole_payload_spool(self):
  manifest=self.archive();stage=self.stage();extract_base(self.repo,manifest,stage,owner=(os.getuid(),os.getgid()));self.assertEqual((stage/'PG_VERSION').read_bytes(),b'14\n')
 def test_link_and_traversal_refused(self):
  for name,kind in [('link',tarfile.SYMTYPE),('../escape',tarfile.REGTYPE)]:
   with self.subTest(name=name):
    # Separate repository identifier for each synthetic archive.
    self.journal.finish('a'*32)
    self.repo=Repository(Store(),b'public-pg-restore-fixture-password',initialize=True)
    manifest=self.archive(name,kind);stage=self.root/('stage-'+str(kind));stage.mkdir()
    with self.assertRaises(IntegrityError):extract_base(self.repo,manifest,stage,owner=(os.getuid(),os.getgid()))
    self.assertFalse((self.root/'escape').exists())
 def test_tar_terminator_does_not_skip_final_hash_validation(self):
  manifest=self.archive();manifest['sha256']='0'*64;stage=self.stage()
  with self.assertRaises(IntegrityError):extract_base(self.repo,manifest,stage,owner=(os.getuid(),os.getgid()))
 def test_sibling_on_production_filesystem_is_refused(self):
  target=self.stage();source=self.root/'production';source.mkdir()
  with self.assertRaisesRegex(IntegrityError,'filesystem separate'):prepare_database(self.repo,'a'*32,target,forbidden_paths=[source],verify_base=lambda *a:None)
  self.assertEqual(list(target.iterdir()),[])
 def test_reader_rejects_unbounded_read(self):
  with self.assertRaises(IntegrityError):Reader(iter([b'one'])).read(-1)
 def test_production_and_nonempty_targets_are_refused_before_remote_reads(self):
  target=self.stage()
  with self.assertRaises(IntegrityError):prepare_database(self.repo,'a'*32,target,forbidden_paths=[self.root],verify_base=lambda *a:None)
  (target/'keep').write_text('preserve')
  with self.assertRaises(IntegrityError):prepare_database(self.repo,'a'*32,target,forbidden_paths=['/unrelated'],verify_base=lambda *a:None)
  self.assertEqual((target/'keep').read_text(),'preserve')
if __name__=='__main__':unittest.main()
