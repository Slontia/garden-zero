"""Read-only runtime prerequisites; does not install, start, snapshot or provision."""
import importlib,json,shutil,subprocess
from pathlib import Path
from nas_runtime import database_parent

def inspect(c):
 from nas_storage import verify
 from nas_pg_backup import details,prepare
 verify(c)
 for executable in ('btrfs','systemd-run','systemctl','ionice','nice'):
  if not shutil.which(executable):raise RuntimeError('Missing native backup prerequisite: '+executable)
 for package in ('cryptography.hazmat.primitives.ciphers.aead','psycopg2.extras'):importlib.import_module(package)
 controllers=set(Path('/sys/fs/cgroup/cgroup.controllers').read_text().split())
 if not {'cpu','io','memory'}<=controllers:raise RuntimeError('Native backup requires cgroup v2 CPU, I/O and memory controls')
 from nas_runtime import user_mode
 if user_mode(c):
  from nas_btrfs_capability import Snapshots
  snapshots=Snapshots(c)
  snapshots.source()  # Registered helper checks source identity and nested subvolumes.
  snapshots.request('budget')
 else:
  nested=subprocess.check_output(['btrfs','subvolume','list','-o',c['data']],text=True)
  if nested.strip():raise RuntimeError('Nested data subvolumes require an explicit backup resource adapter')
 info=details(c)
 registration=prepare(c)  # Detect stale migrated-cluster registration before uploading files.
 major=int(info['version'])//10000
 if major not in (14,18):raise RuntimeError('Physical recovery adapter is validated for PostgreSQL 14 and 18 only')
 data_free=shutil.disk_usage(c['data']).free;internal_free=shutil.disk_usage(database_parent(c)).free
 if data_free<c['critical_outer_free']+4*1024**3:raise RuntimeError('Insufficient data-volume checkpoint safety reserve')
 if internal_free<c.get('critical_image_outer_free',c['critical_outer_free'])+256*1024**2:raise RuntimeError('Insufficient internal-volume online-base safety reserve')
 return {'state':'ready_for_preparation','read_only':True,'filesystem':c['data_storage']['driver'],'postgres_major':major,'database_backup':registration['state'],'resource_controls':['cpu','memory','io'],'data_free':data_free,'internal_free':internal_free,'business_restart':False}
