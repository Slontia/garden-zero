#!/usr/bin/env python3
"""Opt-in READ-ONLY cloud recovery of prior public synthetic fixture, never real data."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import argparse,json,os,stat,subprocess,time
from nasctl import cfg,lock
from nas_backup_control import operation,check
from nas_cloud import metadata
from nas_objects import RcloneStore
from nas_stream import Repository
from nas_stream_restore import restore_files
p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--source-report',type=Path,required=True);p.add_argument('--workspace',type=Path,required=True);p.add_argument('--report',type=Path,required=True);a=p.parse_args()
assert a.run and os.geteuid()==0 and not a.report.exists()
assert os.readlink('/proc/self/ns/mnt')!=os.readlink('/proc/1/ns/mnt')
c=cfg();assert a.source_report.parent.resolve()==Path(c['host'])/'runtime';previous=json.loads(a.source_report.read_text());assert previous['state']=='PASS' and previous['namespace'].startswith('native-test-')
base=a.workspace;assert base.parent==Path('/run/nas') and base.name.startswith('cloud-restore-eval-') and base.is_dir()
work=base/'fixture';work.mkdir();loop=None;tmpfs=False;mounted=False;outcome={'state':'running'}
def run(args):return subprocess.check_output(list(map(str,args)),text=True,stderr=subprocess.STDOUT).strip()
try:
 with lock(shared=True,blocking=True),operation(c,'cloud'):
  run(['mount','-t','tmpfs','-o','size=128m,nosuid,nodev','tmpfs',work]);tmpfs=True
  image=work/'new-target.img';fd=os.open(image,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600);os.ftruncate(fd,512*1024**2);os.close(fd);assert stat.S_ISREG(image.stat().st_mode)
  run(['mkfs.btrfs','-q','--nodiscard','-d','single','-m','single',image]);loop=run(['losetup','--find','--show',image]);target=work/'restore';target.mkdir();run(['mount','-t','btrfs',loop,target]);mounted=True
  account=next(x for x in metadata(c)['accounts'] if x.get('repository_owned'))
  with RcloneStore(c,account,namespace=previous['namespace']) as store:
   def refuse(*args,**kwargs):raise AssertionError('Recovery test must never upload')
   store.put=refuse
   repo=Repository(store,b'public-fixture-only-key-no-personal-payload',expected=previous['repository'])
   head=repo.head('data');assert head['sequence']==3
   result=restore_files(repo,head['commit'],target,source_filesystem=c['data_storage']['uuid'],check=check)
   latest=Path(result['directory'])/result['snapshot'];assert (latest/'note.txt').read_bytes()==b'generated fixture after';assert (latest/'third.txt').read_bytes()==b'third generated point';assert not (latest/'delete.txt').exists();assert not (latest/'rename.txt').exists();assert (latest/'renamed.txt').read_bytes()==b'fixture rename'
   roots=[p for p in Path(result['directory']).iterdir() if p.name.startswith('s-')];assert len(roots)==3
   first=next(p for p in roots if (p/'delete.txt').exists());assert (first/'note.txt').read_bytes()==b'generated fixture before\n'*600
   outcome={'state':'PASS','checks':['actual Aliyun authenticated download','three-point parent chain received on independent filesystem','final file bytes and deletion/rename','original version retained','no cloud writes or production restore'],'chain_length':result['chain_length']}
except BaseException as error:outcome.update(state='FAIL',error=str(error));raise
finally:
 cleanup=[]
 if mounted:
  try:run(['umount',target])
  except Exception as error:cleanup.append(str(error))
 if loop:
  try:assert run(['losetup','-n','-O','BACK-FILE',loop])==str(image);run(['losetup','-d',loop])
  except Exception as error:cleanup.append(str(error))
 if tmpfs:
  for _ in range(20):
   try:run(['umount',work]);break
   except Exception:time.sleep(.1)
  else:cleanup.append('Fixture tmpfs unmount failed')
 if cleanup:outcome.update(state='CLEANUP_FAILED',cleanup_errors=cleanup)
 a.report.write_text(json.dumps(outcome,indent=2))
