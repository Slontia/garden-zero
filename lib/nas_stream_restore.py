"""Authenticated parent-chain planning; explicit bounded restore, never production overwrite."""
from nas_stream import identifier,IntegrityError


def chain(repository,commit,*,resource,maximum=10000):
 """Restore is allowed to scale with history; memory has an explicit ceiling."""
 if not 1<=maximum<=100000:raise ValueError('Invalid restore-chain budget')
 result=[];seen=set();child=None
 while commit is not None:
  identifier(commit)
  if commit in seen:raise IntegrityError('Recovery parent cycle')
  if len(result)>=maximum:raise IntegrityError('Recovery chain exceeds configured budget')
  value=repository.manifest(commit)
  if resource=='data' and value.get('producer',{}).get('posix_namespace') is not None:
   from nas_namespace import validate
   try:validate(value['producer']['posix_namespace'])
   except RuntimeError as error:raise IntegrityError(str(error)) from None
  if value.get('resource')!=resource:raise IntegrityError('Recovery parent resource mismatch')
  if type(value.get('sequence')) is not int or value['sequence']<1:raise IntegrityError('Invalid recovery sequence')
  if child:
   if child.get('previous')!=commit or child['sequence']!=value['sequence']+1:raise IntegrityError('Recovery chain is not contiguous')
   parent=value['producer'];current=child['producer']
   if resource=='data':
    if current.get('source_uuid')!=parent.get('source_uuid') or current.get('filesystem_uuid')!=parent.get('filesystem_uuid') or current.get('parent_uuid')!=parent.get('snapshot_uuid'):raise IntegrityError('Btrfs parent identity mismatch')
   elif resource=='database':
    if current.get('kind')!='postgres-wal':raise IntegrityError('Incremental database resource is not WAL')
    if any(current.get(key)!=parent.get(key) for key in ('system','timeline','image','segment_size')):raise IntegrityError('Database recovery source identity changed')
    end=parent.get('end_lsn',(value.get('result') or {}).get('end_lsn'))
    if end is None or current.get('start_lsn')!=end:raise IntegrityError('Database recovery WAL gap')
  result.append(value);seen.add(commit);child=value;commit=value.get('parent')
 result.reverse()
 if not result:raise IntegrityError('Empty recovery chain')
 if resource=='database' and result[0]['producer'].get('kind')!='postgres-base':raise IntegrityError('Database recovery has no physical baseline')
 if resource=='data' and result[0]['producer'].get('parent_uuid'):raise IntegrityError('Btrfs baseline unexpectedly depends on a parent')
 return result


def restore_files(repository,commit,target,*,source_filesystem,check=lambda:None,maximum=10000):
 """Receive into an EMPTY separate mounted Btrfs volume, publish only after validation."""
 import json,os,secrets,subprocess,threading
 from pathlib import Path
 from nas_btrfs_stream import subvolume_info
 from nas_backup_control import save
 target=Path(target).absolute()
 if target.resolve()!=target or target.is_symlink():raise IntegrityError('Linked recovery target refused')
 def verify():
  check()
  rows=json.loads(subprocess.check_output(['findmnt','-J','--mountpoint',str(target),'-o','FSTYPE,UUID,FSROOT,OPTIONS'],text=True))['filesystems']
  if len(rows)!=1 or rows[0].get('fstype')!='btrfs' or rows[0].get('fsroot')!='/':raise IntegrityError('Recovery requires a separately mounted Btrfs filesystem root')
  row=rows[0]
  if not row.get('uuid') or row['uuid']==source_filesystem or 'rw' not in row['options'].split(','):raise IntegrityError('Recovery target is source filesystem or not writable')
  return row['uuid']
 filesystem=verify()
 if any(target.iterdir()):raise IntegrityError('Recovery target must be empty; no existing files may be overwritten')
 manifests=chain(repository,commit,resource='data',maximum=maximum)
 if any(m['producer'].get('filesystem_uuid')!=source_filesystem for m in manifests):raise IntegrityError('Recovery source filesystem identity mismatch')
 nonce=secrets.token_hex(16);stage=target/('.restore-'+nonce);stage.mkdir(mode=0o700)
 # On errors keep only this unpublished stage for diagnosis. No deletion of
 # existing subvolumes and no production mount or application state changes.
 for manifest in manifests:
  if verify()!=filesystem:raise IntegrityError('Recovery target changed during receive')
  error=bytearray()
  process=subprocess.Popen(['btrfs','receive',str(stage)],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,start_new_session=True)
  def drain():
   while block:=process.stderr.read(4096):
    if len(error)<65536:error.extend(block[:65536-len(error)])
  reader=threading.Thread(target=drain,daemon=True);reader.start()
  try:
   repository.restore(manifest['id'],process.stdin.write,check=check);process.stdin.close()
   if process.wait(timeout=120)!=0:raise IntegrityError('Btrfs receive failed; recovery remains unpublished')
  finally:
   if process.poll() is None:
    import signal
    os.killpg(process.pid,signal.SIGTERM)
    try:process.wait(timeout=10)
    except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=10)
   if not process.stdin.closed:process.stdin.close()
   reader.join(timeout=5);process.stderr.close()
  received=stage/('s-'+manifest['id'])
  if received.is_symlink() or not received.is_dir():raise IntegrityError('Expected received checkpoint is missing')
  info=subvolume_info(received)
  readonly=subprocess.check_output(['btrfs','property','get','-ts',str(received),'ro'],text=True).strip()
  if info.get('Received UUID')!=manifest['producer']['snapshot_uuid'] or readonly!='ro=true':raise IntegrityError('Received checkpoint identity/read-only state mismatch')
 if verify()!=filesystem:raise IntegrityError('Recovery target changed before publication')
 result={'format':1,'state':'verified','repository':repository.id,'commit':commit,'filesystem':filesystem,'snapshot':'s-'+commit,'chain_length':len(manifests),'application_ready':False,'posix_namespace':manifests[-1]['producer'].get('posix_namespace')}
 save(stage/'READY.json',result)
 for directory in (stage,target):
  fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
  try:os.fsync(fd)
  finally:os.close(fd)
 os.rename(stage,target/('recovered-'+nonce))
 fd=os.open(target,os.O_RDONLY|os.O_DIRECTORY)
 try:os.fsync(fd)
 finally:os.close(fd)
 return {**result,'directory':str(target/('recovered-'+nonce))}
