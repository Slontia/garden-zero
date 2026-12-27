"""Application lifecycle orchestration; entrypoints call this module."""
import json,subprocess
from pathlib import Path
from nas_runtime import user_mode,docker,systemctl,unit
from nas_registry import MODULES,BUSINESS,MODULE_POLICY,service_policy
from nas_commands import run,output,compose,inventory,wait_services
from nas_volume import volume,mounted,verify_mount
from nas_state import desired_state,autostart,remember,audit
from nas_operations import database_lock

def mount(c):
 if user_mode(c):
  volume(c);verify_mount(c)
  if (Path(c['host'])/'state/deployment-blocked').exists():raise RuntimeError('Storage incident unresolved')
  from nas_user_storage import verify_container_paths
  versions=json.loads((Path(c['host'])/'config/versions.json').read_text())
  verify_container_paths(c,versions['NAS_WEB_IMAGE']['image'])
  return
 from nas_storage import configured,mount_data
 if configured(c):mount_data(c)
 if (Path(c['host'])/'state/deployment-blocked').exists():raise RuntimeError('Storage incident unresolved; mount is blocked')
 volume(c)
 image=Path(c['image'])
 if image.is_symlink() or not image.is_file():raise RuntimeError('Database image missing or symlink')
 if output(['blkid','-s','UUID','-o','value',image])!=c['image_uuid']:raise RuntimeError('Image UUID mismatch')
 if mounted(c):verify_mount(c);return
 if output(['losetup','-j',image]):raise RuntimeError('Image already attached outside managed mount; inspect before continuing')
 # Read-only check, never run a repairing fsck automatically.
 run(['e2fsck','-fn',image],stdout=subprocess.DEVNULL)
 point=Path(c['mount']);point.mkdir(parents=True,exist_ok=True)
 if any(point.iterdir()):raise RuntimeError('Nonempty unmounted database directory; refusing mount')
 loop=output(['losetup','--find','--show','--nooverlap',image])
 try:
  run(['mount','-t','ext4','-o','nodev,nosuid,noexec',loop,point]);verify_mount(c)
 except Exception:
  if not mounted(c):run(['losetup','-d',loop])
  raise
 (point/'postgres').mkdir(mode=0o700,exist_ok=True)
 audit(c,'mount',{'uuid':c['image_uuid']})
 from nas_recovery_state import record_storage_validation
 record_storage_validation(c)

def start(c,module,enable_all=False):
 if (Path(c['host'])/'state/deployment-blocked').exists():raise RuntimeError('Storage incident unresolved; NAS write startup is blocked. Inspect the configured runtime state directory.')
 if user_mode(c):
  from nas_runtime import verify_daemon
  verify_daemon(c)
 from nas_storage import configured,mount_data
 if configured(c):mount_data(c)
 if user_mode(c):mount(c)
 from nas_lifecycle_plan import starting,parent_services
 parents=parent_services(module)
 if parents:
  active={r['service']:r for r in inventory(c)}
  if not all(active.get(service,{}).get('state')=='running' and active[service]['health']=='healthy' for service in parents):raise RuntimeError('请先开启所属应用，再启用此功能')
 modules=starting(c,module,desired_state(c),enable_all=enable_all)
 if c.get('sso',{}).get('enabled') and any(MODULE_POLICY.get(m,{}).get('sso_client') for m in modules):
  active={row['service']:row for row in inventory(c)}
  for provider,spec in MODULE_POLICY.items():
   if spec.get('identity_provider') and provider not in modules and not all(active.get(service,{}).get('health')=='healthy' and active[service]['state']=='running' for service in MODULES[provider]):modules.insert(0,provider)
 for selected in modules:
  credentials=MODULE_POLICY.get(selected,{}).get('credentials')
  if credentials and not (Path(c['host'])/'config'/credentials).is_file():raise RuntimeError('Prepared module credentials are missing: '+selected)
 from nas_access import validate_compose
 definition=json.loads(output(docker(c)+['compose','--project-name',c['project'],'--env-file',str(Path(c['host'])/'config/compose.env'),'-f',str(Path(c['host'])/'config/nas.yml'),'--profile','*','config','--format','json']))
 validate_compose(c,definition)
 minimum=max((MODULE_POLICY.get(m,{}).get('minimum_memory',0) for m in modules),default=0)
 if minimum:
  total=int(next(line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemTotal:')))*1024
  if total<minimum:raise RuntimeError('Selected feature exceeds visible host memory; keep it disabled or increase the host/VM memory limit')
 from nas_upgrade_guard import ensure_start,blocked_services
 if module=='all':
  blocked=blocked_services(c)
  modules=[m for m in modules if not set(MODULES[m])&blocked]
 ensure_start(c,sum([MODULES[m] for m in modules],[]))
 remember(c,modules,True)
 infra=[m for m in modules if MODULE_POLICY.get(m,{}).get('controller')]
 if infra:run(systemctl(c,'start',unit(c,'agent')),stdout=subprocess.DEVNULL)
 if infra:
  compose(c,'up','-d','--no-build',*sum([MODULES[m] for m in infra],[]))
 if any(MODULE_POLICY.get(m,{}).get('database') or MODULE_POLICY.get(m,{}).get('database_provider') for m in modules):
  mount(c)
  with database_lock(c):
   database_services=[service for m,spec in MODULE_POLICY.items() if spec.get('database_provider') for service in MODULES[m]]
   compose(c,'up','-d','--no-build','--wait','--wait-timeout','120',*database_services)
   wait_services(c,database_services)
   from nas_database import provision,finish_initialization
   finish_initialization(c)
   provision(c)
 if any(m in BUSINESS for m in modules):volume(c)
 services=sum([MODULES[m] for m in modules],[])
 if services:compose(c,'up','-d','--no-build','--wait','--wait-timeout','600',*services)
 if services:wait_services(c,services)
 from nas_lifecycle_hooks import ready
 for selected in modules:
  adapter=MODULE_POLICY.get(selected,{}).get('ready_adapter')
  if adapter:ready(adapter,c)
 if any(MODULE_POLICY.get(m,{}).get('readiness')=='management' for m in modules):
  from nas_ready import wait_meta_ready
  wait_meta_ready(c,modules)
 from nas_recovery_state import manual_started
 manual_started(c,services)
 audit(c,'start',modules)

def stop(c,module,remember_selection=True):
 if module=='all':
  from nas_recovery_state import pause
  pause(c)
 from nas_lifecycle_plan import stopping,stop_groups
 modules=stopping(module,BUSINESS)
 if remember_selection:remember(c,modules,False)
 services=sum([MODULES[m] for m in modules],[])
 # Application first; database last. `stop` never removes volumes or images.
 existing={x['service'] for x in inventory(c)}
 for group in stop_groups(services):
  selected=[s for s in group if s in services and s in existing]
  if selected:compose(c,'stop','--timeout','90',*selected)
 for x in inventory(c):
  if x['service'] in services and (x['state']!='exited' or x['exit_code']==137 or (service_policy(x['service']).get('clean_exit') and x['exit_code']!=0)):
   raise RuntimeError('Unclean stop; database image retained mounted: '+x['service'])
 if module=='all':
  unmount(c)
  from nas_storage import configured,unmount_data
  if configured(c):unmount_data(c)
 audit(c,'stop',modules)

def unmount(c):
 if user_mode(c):return  # Database is a host-provided directory, not a loop mount.
 if any((service_policy(x['service']).get('database') or service_policy(x['service']).get('database_provider')) and x['state']=='running' for x in inventory(c)):raise RuntimeError('Database consumers still running')
 for row in inventory(c):
  if service_policy(row['service']).get('clean_exit') and row['exit_code']!=0:raise RuntimeError('Unclean database exit; refusing unmount')
 if mounted(c):
  loop=verify_mount(c);run(['umount',c['mount']]);run(['losetup','-d',loop]);audit(c,'unmount','success')
 elif output(['losetup','-j',c['image']]):raise RuntimeError('Unmanaged loop attachment remains')
