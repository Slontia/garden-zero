#!/usr/bin/env python3
"""Explicit native backup preparation and authenticated recovery-stream export.

No automatic format, application stop, cloud prune or production restore.
"""
import sys
sys.dont_write_bytecode=True
import argparse,json
from nas_configuration import cfg
from nas_operations import lock
from nas_cloud_state import metadata


def main():
 parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='action',required=True)
 commands.add_parser('preflight')
 prepare=commands.add_parser('prepare');prepare.add_argument('--apply',action='store_true')
 rebind=commands.add_parser('rebind-database');rebind.add_argument('--from-system',required=True);rebind.add_argument('--to-system',required=True);rebind.add_argument('--apply',action='store_true')
 for name in ('inspect','export-stream','plan-restore','restore-files','prepare-database'):
  command=commands.add_parser(name);command.add_argument('--account',required=True)
  if name in ('export-stream','plan-restore','restore-files','prepare-database'):command.add_argument('--commit',required=True)
  if name=='export-stream':command.add_argument('--stdout',action='store_true',required=True)
  if name=='plan-restore':command.add_argument('--resource',choices=('data','database','configuration'),required=True)
  if name in ('restore-files','prepare-database'):command.add_argument('--target',required=True)
 args=parser.parse_args();c=cfg()
 from nas_native_config import require_cloud
 require_cloud(c)
 from nas_native import Manager,password
 from nas_objects import RcloneStore
 from nas_stream import Repository,identifier
 if args.action=='preflight':
  from nas_native_preflight import inspect
  print(json.dumps(inspect(c),indent=2));return
 if args.action=='rebind-database':
  from nas_pg_backup import rebind
  with lock(c=c):result=rebind(c,args.from_system,args.to_system,apply=args.apply)
  print(json.dumps(result));return
 if args.action=='prepare':
  from nas_pg_backup import prepare
  from nas_storage import verify
  verify(c)
  if not args.apply:print(json.dumps({'state':'review_only','database':prepare(c),'checkpoint_accounting':'not_changed','business_restart':False}));return
  # Initial accounting is maintenance, separate from daily commit work.
  with lock(c=c):
   result=Manager(c).prepare()
   from nas_runtime import user_mode
   if user_mode(c):
    from pathlib import Path
    from nas_backup_control import save
    c['backup_capability_registered']=True
    save(Path(c['host'])/'config/config.json',c)
  print(json.dumps(result));return
 account=next((a for a in metadata(c)['accounts'] if a['id']==args.account),None)
 if not account or account.get('native_repository',{}).get('state')!='ready':raise RuntimeError('No verified native repository registered for that account')
 with lock(shared=True, c=c),RcloneStore(c,account) as store:
  repo=Repository(store,password(c),expected=account['native_repository']['id'])
  if args.action=='inspect':
   print(json.dumps({'repository':repo.id,'heads':{key:repo.head(key) for key in ('data','database','configuration')}},indent=2));return
  ident=identifier(args.commit)
  if args.action=='plan-restore':
   from nas_stream_restore import chain
   print(json.dumps(chain(repo,ident,resource=args.resource),indent=2));return
  if args.action=='restore-files':
   from nas_stream_restore import restore_files
   result=restore_files(repo,ident,args.target,source_filesystem=c['data_storage']['uuid']);print(json.dumps(result,indent=2));return
  if args.action=='prepare-database':
   import subprocess
   from pathlib import Path
   from nas_runtime import docker
   from nas_pg_restore import prepare_database
   image=json.loads((Path(c['host'])/'config/versions.json').read_text())['POSTGRES_IMAGE']['image']
   from nas_images import reference_identity
   image_id=reference_identity(json.loads(subprocess.check_output(docker(c)+['image','inspect',image],text=True))[0],image)
   def verify_base(directory,producer):
    if producer.get('image')!=image_id:raise RuntimeError('Recovery requires the exact captured PostgreSQL image')
    from nas_runtime import user_mode
    subprocess.run(docker(c)+['run','--rm','--network','none','--read-only','--user','0:0' if user_mode(c) else '999:999','--cap-drop=ALL','--security-opt=no-new-privileges:true','--memory','256m','--memory-swap','256m','--cpus','0.25','--mount',f'type=bind,source={directory},target=/restore,readonly','--entrypoint','pg_verifybackup',image,'/restore'],check=True,stdout=sys.stderr)
   import os
   from nas_runtime import user_mode
   result=prepare_database(repo,ident,args.target,forbidden_paths=[c['data_storage']['mount'],c['host'],c['mount']],verify_base=verify_base,owner=(os.getuid(),os.getgid()) if user_mode(c) else (999,999))
   print(json.dumps(result,indent=2));return
  if sys.stdout.isatty():raise RuntimeError('Refusing to print a plaintext binary recovery stream on a terminal')
  repo.restore(ident,sys.stdout.buffer.write)
  sys.stdout.buffer.flush()

if __name__=='__main__':
 try:main()
 except Exception as error:raise SystemExit('Native backup: '+str(error))
