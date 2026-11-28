"""Prepare an unpublished PostgreSQL recovery tree from authenticated base/WAL streams."""
import io,os,secrets,shutil,tarfile
from pathlib import Path,PurePosixPath
from nas_stream import IntegrityError
from nas_stream_restore import chain
from nas_pg_stream import WalWriter
from nas_backup_control import save

class Reader:
 """Pull bounded decrypted chunks without spooling a TAR or complete base locally."""
 def __init__(self,blocks):self.blocks=iter(blocks);self.current=memoryview(b'');self.offset=0;self.done=False
 def read(self,size):
  if not 0<=size<=16*1024**2:raise IntegrityError('Invalid archive read budget')
  result=bytearray()
  while len(result)<size:
   if self.offset==len(self.current):
    try:self.current=memoryview(next(self.blocks));self.offset=0
    except StopIteration:self.done=True;break
   amount=min(size-len(result),len(self.current)-self.offset);result.extend(self.current[self.offset:self.offset+amount]);self.offset+=amount
  return bytes(result)
 def finish(self):
  # TAR readers stop at terminators; exhaust the encrypted stream as well to
  # authenticate its final pages, length and complete-stream hash.
  self.current=memoryview(b'');self.offset=0
  for _ in self.blocks:pass
  self.done=True


def extract_base(repository,manifest,stage,*,check=lambda:None,owner=(999,999)):
 reader=Reader(repository.restore_blocks(manifest,check=check));total=0
 with tarfile.open(fileobj=reader,mode='r|') as archive:
  for member in archive:
   check();name=member.name.removeprefix('./');path=PurePosixPath(name)
   if name in ('','.'):continue
   if path.is_absolute() or any(part in ('','..') for part in path.parts):raise IntegrityError('Unsafe PostgreSQL archive path')
   if not member.isdir() and not member.isreg():raise IntegrityError('Linked or special PostgreSQL archive member refused')
   total+=member.size
   if member.size<0 or total>manifest['bytes']:raise IntegrityError('Archive logical size exceeds authenticated stream budget')
   target=stage.joinpath(*path.parts)
   if target.parent.resolve()!=target.parent or not target.parent.resolve().is_relative_to(stage.resolve()):raise IntegrityError('PostgreSQL archive traverses a link')
   target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
   if member.isdir():target.mkdir(mode=0o700,exist_ok=True)
   else:
    with archive.extractfile(member) as source,target.open('xb') as output:
     while block:=source.read(1024**2):check();output.write(block)
     output.flush();os.fsync(output.fileno())
    target.chmod(member.mode&0o700)
   os.chown(target,*owner,follow_symlinks=False)
 reader.finish()
 # Implicit TAR parent directories also need the pinned server's ownership.
 for directory,_,_ in os.walk(stage):os.chown(directory,*owner)


def prepare_database(repository,commit,target,*,forbidden_paths,verify_base,check=lambda:None,owner=(999,999)):
 target=Path(target).absolute()
 if not forbidden_paths:raise IntegrityError('Production source exclusions are required')
 if target.resolve()!=target or not target.is_dir():raise IntegrityError('Recovery target must be an existing unlinked directory')
 for source in forbidden_paths:
  source=Path(source).resolve()
  if target.is_relative_to(source):raise IntegrityError('Cannot restore inside production data or runtime storage')
  if source.exists() and target.stat().st_dev==source.stat().st_dev:raise IntegrityError('Database recovery requires a filesystem separate from production storage')
 if any(target.iterdir()):raise IntegrityError('Database recovery target must be empty')
 manifests=chain(repository,commit,resource='database');baseline=manifests[0]
 if shutil.disk_usage(target).free<baseline['bytes']*2+64*1024**2:raise IntegrityError('Insufficient explicitly selected recovery space')
 nonce=secrets.token_hex(16);stage=target/('.pg-restore-'+nonce);stage.mkdir(mode=0o700);os.chown(stage,*owner)
 extract_base(repository,baseline,stage,check=check,owner=owner)
 verify_base(stage,baseline['producer'])  # Official pg_verifybackup, before WAL changes.
 for manifest in manifests[1:]:
  check();tag=manifest['producer'];writer=WalWriter(stage/'pg_wal',tag['start_lsn'],tag['end_lsn'],tag['timeline'],tag['segment_size'])
  repository.restore(manifest['id'],writer.write,check=check);writer.finish()
 last=manifests[-1];tag=last['producer'];end=tag.get('end_lsn',(last.get('result') or {}).get('end_lsn'))
 if end is None:raise IntegrityError('Database recovery endpoint is missing')
 # This is a prepared tree, not a running or SQL-validated recovered database.
 # Only packaged WAL is available; replay until its valid end, never set an
 # end-of-record flush LSN as a start-of-record recovery_target_lsn.
 auto=stage/'postgresql.auto.conf'
 with auto.open('a') as stream:
  stream.write("\nrestore_command='false'\nprimary_conninfo=''\nprimary_slot_name=''\narchive_command=''\narchive_mode='off'\narchive_cleanup_command=''\nrecovery_end_command=''\nrecovery_target=''\nrecovery_target_name=''\nrecovery_target_time=''\nrecovery_target_xid=''\nrecovery_target_lsn=''\nrecovery_target_timeline='"+str(tag['timeline'])+"'\nrecovery_target_action='promote'\n");stream.flush();os.fsync(stream.fileno())
 signal=stage/'recovery.signal';signal.touch(exist_ok=False);os.chown(signal,*owner)
 result={'format':1,'state':'prepared','repository':repository.id,'commit':commit,'chain_length':len(manifests),'timeline':tag['timeline'],'end_lsn':end,'image':tag.get('image'),'requires_isolated_replay_and_sql_validation':True}
 save(stage/'RECOVERY.json',result);os.chown(stage/'RECOVERY.json',*owner)
 final=target/('prepared-postgres-'+nonce);os.rename(stage,final)
 directory=os.open(target,os.O_RDONLY|os.O_DIRECTORY)
 try:os.fsync(directory)
 finally:os.close(directory)
 return {**result,'directory':str(final)}
