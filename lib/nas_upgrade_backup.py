"""Read-only, conservative cloud coverage assessment for an upgrade boundary."""
import datetime,logging,tempfile
from pathlib import Path

RESOURCES=('data','database','configuration')

def result(state,reason,**extra):
 return {'state':state,'reason':reason,'checked_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),**extra}

def matches(manifests,source,database,configuration_hash):
 from nas_pg_stream import lsn
 data=manifests['data']['producer'];db=manifests['database'];tag=db['producer']
 return (data['source_uuid']==source['uuid'] and source['generation']<=data['creation_generation']
         and all(tag.get(k)==database.get(k) for k in ('system','timeline','image'))
         and tag.get('end_lsn',(db.get('result') or {}).get('end_lsn'))==lsn(database['flush_lsn'])
         and manifests['configuration']['producer'].get('content')==configuration_hash)

def configuration_hash(c):
 from nas_runtime import user_mode
 from nas_backup_config import archive_config
 # The rootless capture already bounds its private container tmpfs to 128 MiB
 # and refuses output above 64 MiB before streaming any bytes to this file.
 if not user_mode(c) or not Path('/dev/shm').is_dir():raise RuntimeError('Bounded configuration capture unavailable')
 with tempfile.TemporaryDirectory(prefix='upgrade-coverage-',dir='/dev/shm') as directory:
  path=Path(directory)/'config.tar';archive_config(c,path)
  if path.stat().st_size>64*1024**2:raise RuntimeError('Configuration capture exceeded budget')
  from nas_backup_config import content_fingerprint
  return content_fingerprint(path)

def archived_configuration(repo, manifest):
 """Read existing recovery material without changing older cloud history."""
 from nas_config_content import MAXIMUM
 from nas_backup_config import content_fingerprint
 if type(manifest.get('bytes')) is not int or not 0<=manifest['bytes']<=MAXIMUM:
  raise ValueError('Configuration recovery content exceeds comparison budget')
 with tempfile.TemporaryDirectory(prefix='upgrade-archive-',dir='/dev/shm') as directory:
  path=Path(directory)/'config.tar';count=0
  with path.open('xb') as stream:
   def write(data):
    nonlocal count
    count+=len(data)
    if count>MAXIMUM:raise ValueError('Configuration stream exceeds comparison budget')
    return stream.write(data)
   repo.restore(manifest['id'],write)
  if count!=manifest['bytes']:raise ValueError('Configuration stream size mismatch')
  return content_fingerprint(path)


def assess(c):
 try:return inspect(c)
 except Exception as error:
  logging.getLogger(__name__).warning('Upgrade backup coverage unavailable: %s',type(error).__name__)
  return result('unknown','无法确认当前数据已完整备份到云端。')

def inspect(c):
 from nas_native_config import enabled
 from nas_cloud_state import metadata
 if not enabled(c):return result('unknown','当前备份引擎无法验证升级前的云端覆盖范围。')
 accounts=metadata(c)['accounts']
 if not accounts:return result('missing','尚未连接云端备份。')
 candidates=[a for a in accounts if all(a.get('backup',{}).get('resources',{}).get(k,{}).get('commit') for k in RESOURCES)
             and a.get('native_repository',{}).get('state')=='ready']
 if not candidates:return result('incomplete','未找到文件、数据库和配置均已完整提交的云端备份记录。')
 from nas_runtime import user_mode
 from nas_btrfs_stream import Snapshots
 if user_mode(c):
  from nas_btrfs_capability import Snapshots
 from nas_pg_backup import Client
 from nas_pg_stream import lsn
 from nas_recovery_secret import password
 from nas_objects import RcloneStore
 from nas_stream import Repository
 snapshots=Snapshots(c);client=Client(c)
 for account in candidates:
  try:
   with RcloneStore(c,account) as store:
    repo=Repository(store,password(c),expected=account['native_repository']['id'])
    manifests={}
    for resource in RESOURCES:
     recorded=account['backup']['resources'][resource]
     head=repo.head(resource,recorded['sequence'])
     if not head:raise RuntimeError('Missing committed resource')
     manifests[resource]=repo.manifest(head['commit'])
    source=snapshots.source();database=client.identity()
    # Short-circuit before capturing config when files/WAL are already newer.
    if not matches(manifests,source,database,manifests['configuration']['producer'].get('content')):continue
    if not manifests['configuration']['producer'].get('content'):
     manifests['configuration']['producer']['content']=archived_configuration(repo,manifests['configuration'])
    digest=configuration_hash(c)
    if matches(manifests,source,database,digest) and snapshots.source()==source and client.identity()==database:
     return result('verified','检查时点的文件、数据库和配置与已提交云端备份一致。',account=account['id'],commits={k:v['id'] for k,v in manifests.items()})
  except Exception as error:
   logging.getLogger(__name__).warning('Upgrade backup target check unavailable: %s',type(error).__name__)
 return result('unknown','当前数据可能有新增变化，或无法验证云端备份已覆盖全部文件、数据库和配置。')
