#!/usr/bin/env python3
"""Create or safely resume a user-owned instance; no sudo, mounts or reinitialization."""
import sys
sys.dont_write_bytecode = True
import argparse
import getpass
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
from pathlib import Path
from nas_paths import absolute, validate, default_pointer
from nas_prerequisites import require as check_host
from nas_runtime import identity, docker, verify_daemon, runtime_dir, control_dir, unit_directory, unit_names
from nas_user_storage import filesystem, subvolume
from nas_ports import DEFAULTS, configured, TCP

ROOT = Path(__file__).resolve().parents[1]


def safe(value, name):
    path = absolute(str(value), name)
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise RuntimeError('Linked deployment path: ' + name)
    return path


def parent_existing(path):
    while not path.exists(): path = path.parent
    return path


def plan(instance, storage, host=None, database=None, offset=0):
    if os.geteuid() == 0: raise RuntimeError('Run as the intended NAS owner without sudo')
    if not re.fullmatch('[a-z][a-z0-9-]{0,31}', instance): raise RuntimeError('Invalid instance name')
    pool = safe(storage, 'storage')
    row = filesystem(pool)
    if row['fstype'] not in ('btrfs', 'ext4', 'xfs'): raise RuntimeError('User data requires Btrfs, ext4 or XFS')
    native = row['fstype'] == 'btrfs'
    if native and not shutil.which('btrfs'): raise RuntimeError('Btrfs storage requires btrfs-progs')
    base = pool / instance
    host = safe(host or Path.home() / '.local/share/garden-zero' / instance, 'host')
    db = safe(database or host / 'databases', 'database')
    for name, path in (('instance storage', base), ('runtime', host), ('database', db)):
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise RuntimeError('Existing nonempty ' + name + '; initialization is not migration')
        if not os.access(parent_existing(path), os.W_OK | os.X_OK):
            raise RuntimeError('Host must authorize path: ' + str(path))
    # system/database cannot live inside the instance's user-data subvolume.
    data = base / 'data'
    c = {'schema': 2, 'instance_id': instance, 'execution': {'mode': 'user', 'uid': os.geteuid()},
         'project': 'garden-' + instance, 'root': str(ROOT),
         'host': str(host), 'system': str(host), 'data': str(data), 'mount': str(db),
         'database_storage': {'driver': 'directory', 'path': str(db)},
         'backup_root': str(host / 'backups'), 'database_location': 'directory',
         'critical_outer_free': 16 * 1024**3, 'critical_image_outer_free': 16 * 1024**3,
         'remote_access': {'provider': 'local'}, 'network_listeners': {'tcp_ipv4': '127.0.0.1', 'tcp_ipv6': '::1'},
         'ports': {key: value + offset for key, value in DEFAULTS.items()},
         'autostart': ['meta', 'postgres'], 'ml_enabled': False,
         'cloud_backup_engine': 'btrfs-v1' if native else 'disabled', 'backup_capability_registered': False,
         'backup_hour': 3, 'backup_keep': 14, 'cloud_repository': None, 'hdd_root': None,
         'sync_folders_pending': True, 'file_access': {'mode': 'full_sync', 'write_roots': ['shared'],
         'writer_selection': 'disabled', 'implemented': True}}
    identity(c); validate(c); configured(c); verify_daemon(c, register_namespace=True)
    if any((unit_directory(c) / name).exists() for name in unit_names(c)):
        raise RuntimeError('This instance already has installed user services')
    if subprocess.check_output(docker(c) + ['ps', '-aq', '--filter', 'label=com.docker.compose.project=' + c['project']], text=True).strip():
        raise RuntimeError('This instance already has containers')
    if runtime_dir(c).exists() and any(runtime_dir(c).iterdir()):
        raise RuntimeError('Instance runtime state already exists')
    for key, port in configured(c).items():
        if port < 1024: raise RuntimeError('User-mode endpoints require unprivileged ports')
        for address in (('127.0.0.1', '::1') if key in TCP else ('127.0.0.1',)):
            with socket.socket(socket.AF_INET6 if ':' in address else socket.AF_INET) as listener:
                try: listener.bind((address, port))
                except OSError: raise RuntimeError('Host port occupied; choose another port offset: ' + str(port)) from None
    if base == host or base.is_relative_to(host) or host.is_relative_to(base):
        raise RuntimeError('Runtime and instance storage must be separate paths')
    for path in (pool, parent_existing(host), parent_existing(db)):
        if shutil.disk_usage(path).free < 20 * 1024**3:
            raise RuntimeError('Storage needs at least 20 GiB free for guarded startup')
    filesystem(parent_existing(db))
    c['data_storage'] = {'driver': 'btrfs-path' if native else 'directory', 'filesystem': row['fstype'], 'mount': str(pool), 'uuid': row['uuid'],
                         'state': str(base / 'backup-state')}
    return c


def write_new(path, data, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, 'w') as stream:
        stream.write(data); stream.flush(); os.fsync(stream.fileno())


def initialize(c, password):
    if not 12 <= len(password) or len(password.encode()) > 72 or any(ord(x) < 32 for x in password):
        raise RuntimeError('Password must be at least 12 characters and at most 72 UTF-8 bytes')
    host = safe(c['host'], 'host'); base = safe(Path(c['data']).parent, 'instance storage')
    # Exclusive creation prevents repeated/partial initialization from changing credentials.
    for path in (host, base):
        if path.exists():
            if any(path.iterdir()): raise RuntimeError('Initialization target changed since preview')
        else: path.mkdir(mode=0o700, parents=True)
    from nas_user_storage import verify_private_storage
    verify_private_storage(host)
    write_new(host / '.initializing', 'Partial initialization; inspect before retrying.\n')
    for name in ('config', 'secrets', 'state', 'runtime', 'logs', 'installed', 'backups', 'cache/ml', 'exports', 'archive'):
        (host / name).mkdir(mode=0o700, parents=True, exist_ok=True)
    observed = filesystem(c['data_storage']['mount'])
    if observed['uuid'] != c['data_storage']['uuid']: raise RuntimeError('Storage identity changed')
    if c['data_storage']['driver'] == 'btrfs-path':
        subprocess.run(['btrfs', 'subvolume', 'create', c['data']], check=True, stdout=subprocess.DEVNULL)
        Path(c['data']).chmod(0o755)
        c['data_storage']['subvolume_uuid'] = subvolume(c['data'])['UUID']
    else:
        Path(c['data']).mkdir(mode=0o755)
        c['data_storage']['inode'] = Path(c['data']).stat().st_ino
        c['data_storage']['owner_uid'] = os.geteuid()
    Path(c['data_storage']['state']).mkdir(mode=0o700)
    database = safe(c['mount'], 'database'); database.mkdir(mode=0o700, parents=True, exist_ok=True)
    c['database_storage'].update(uuid=filesystem(database)['uuid'], inode=database.stat().st_ino)
    (database / 'postgres').mkdir(mode=0o700)
    from nas_registry import APPS
    for app in APPS.values():
        if app.get('data_read_only'): continue
        for name in app.get('data_paths', []):
            if not re.fullmatch('[a-z][a-z0-9_-]*', name): raise RuntimeError('Invalid declared data directory')
            (Path(c['data']) / name).mkdir(mode=0o755)
    salt = secrets.token_bytes(16)
    credentials = {'admin-password.txt': password + '\n', 'admin.json': json.dumps({'username': 'admin',
                   'salt': salt.hex(), 'hash': hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex()}),
                   'agent-token': secrets.token_hex(32), 'postgres-password': secrets.token_hex(32),
                   'backup-password': secrets.token_hex(32), 'smb-password': secrets.token_hex(24)}
    for name, value in credentials.items(): write_new(host / 'secrets' / name, value)
    runtime_dir(c).mkdir(mode=0o700, parents=True, exist_ok=True)
    control_dir(c).mkdir(mode=0o700, exist_ok=True)
    config = host / 'config/config.json'; write_new(config, json.dumps(c, indent=2) + '\n')
    write_new(host / 'state/database-initialization.json', json.dumps({'state': 'pending', 'database': str(database)}))
    (host / '.initializing').rename(host / 'state/initialization-completed')
    return config


def register_first_default(config):
    """Do not replace another instance, including a stale or concurrent selection."""
    pointer = default_pointer()
    pointer.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        write_new(pointer, str(config) + '\n')
    except FileExistsError:
        return False
    return True


def existing_instance(args):
    """Adopt only a completed initialization with matching owner and storage identity."""
    if not re.fullmatch('[a-z][a-z0-9-]{0,31}', args.instance):
        raise RuntimeError('Invalid instance name')
    host = safe(args.host or Path.home() / '.local/share/garden-zero' / args.instance, 'host')
    config = safe(host / 'config/config.json', 'config')
    if not config.exists():
        return None
    if (host / '.initializing').exists():
        raise RuntimeError('Partial initialization; inspect before retrying')
    for path in (host, config, safe(host / 'state/initialization-completed', 'receipt')):
        if path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o077:
            raise RuntimeError('Existing instance ownership or private permissions invalid')
    c = json.loads(config.read_text())
    expected = {'instance_id': args.instance, 'project': 'garden-' + args.instance,
                'root': str(ROOT), 'host': str(host), 'system': str(host)}
    if any(c.get(key) != value for key, value in expected.items()):
        raise RuntimeError('Existing instance identity or source checkout conflicts with setup arguments')
    if c.get('execution', {}).get('mode') != 'user' or c['execution'].get('uid') != os.geteuid():
        raise RuntimeError('Existing instance belongs to another runtime or user')
    pool = safe(args.storage, 'storage')
    if c.get('data_storage', {}).get('mount') != str(pool) or c.get('data') != str(pool / args.instance / 'data'):
        raise RuntimeError('Existing storage conflicts with setup arguments; setup cannot migrate data')
    if args.database_directory and c.get('mount') != str(safe(args.database_directory, 'database')):
        raise RuntimeError('Existing database conflicts with setup arguments')
    if args.port_offset is not None and configured(c) != {k: v + args.port_offset for k, v in DEFAULTS.items()}:
        raise RuntimeError('Existing ports conflict with setup arguments')
    for name in ('admin-password.txt', 'admin.json', 'agent-token', 'postgres-password', 'backup-password', 'smb-password'):
        path = safe(host / 'secrets' / name, 'credential')
        if not path.is_file() or path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o077 or not path.stat().st_size:
            raise RuntimeError('Existing credentials incomplete or not private; refusing regeneration')
    identity(c); validate(c); verify_daemon(c)
    from nas_user_storage import verify_data, verify_database
    verify_data(c); verify_database(c)
    return c


def deployment_completed(c):
    path = safe(Path(c['host']) / 'state/deployment.json', 'deployment receipt')
    if not path.exists():
        return False
    report = json.loads(path.read_text())
    return report.get('state') == 'PASS' and (report.get('start_requested') is True or
        any('account' in step for step in report.get('steps', [])))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--instance', required=True); p.add_argument('--storage', required=True)
    p.add_argument('--host'); p.add_argument('--database-directory'); p.add_argument('--port-offset', type=int)
    p.add_argument('--check', action='store_true'); p.add_argument('--deploy', action='store_true')
    args = p.parse_args()
    if args.check and args.deploy: raise RuntimeError('--check cannot deploy')
    check_host()
    existing = existing_instance(args)
    c = existing or plan(args.instance, args.storage, args.host, args.database_directory, args.port_offset or 0)
    print(json.dumps({'mode': 'read_only_plan', 'config': c, 'mounts_changed': False}, ensure_ascii=False, indent=2))
    config = Path(c['host']) / 'config/config.json' if existing else None
    if existing:
        subprocess.run(['bash', str(ROOT / 'lib/deploy.sh'), '--check'],
                       env={**os.environ, 'NAS_HOST_CONFIG': str(config)}, check=True)
    if args.check: return
    if not existing:
        password = getpass.getpass('设置管理密码（至少 12 位）： ')
        if password != getpass.getpass('再次输入密码： '): raise RuntimeError('Passwords do not match')
        if input('确认创建这个全新实例？[y/N]： ').lower().strip() != 'y': return
        config = initialize(c, password)
    import shlex
    selected = register_first_default(config)
    print('Initialized: ' + str(config), flush=True)
    print('Default instance registered.' if selected else 'Existing default instance preserved.', flush=True)
    resume = 'NAS_HOST_CONFIG=' + shlex.quote(str(config)) + ' bash bin/garden deploy --apply --build --fetch --start'
    if args.deploy and existing and deployment_completed(c):
        print('Previously deployed; reporting current status without changing saved choices or restarting services.')
        subprocess.run(['bash', str(ROOT / 'lib/host-command.sh'), 'status'],
                       env={**os.environ, 'NAS_HOST_CONFIG': str(config)}, check=True)
    elif args.deploy:
        try:
            subprocess.run(['bash', str(ROOT / 'lib/deploy.sh'), '--apply', '--build', '--fetch', '--start'],
                           env={**os.environ, 'NAS_HOST_CONFIG': str(config)}, check=True)
        except subprocess.CalledProcessError as error:
            raise RuntimeError('Instance initialized; repeat the same setup --deploy command safely, or resume directly:\n' + resume) from error
        print('Open: http://127.0.0.1:' + str(c['ports']['meta']))
    else:
        print('Deploy this instance: ' + resume)
    if not selected:
        print('Select this instance: bash bin/garden use ' + shlex.quote(str(config)))
    if os.environ.get('NAS_HOST_CONFIG'):
        print('NAS_HOST_CONFIG overrides the default selection; unset it before using the default.')
    from nas_native_config import availability
    print('Cloud backup: ' + availability(c)['reason'])


if __name__ == '__main__':
    try: main()
    except Exception as error: raise SystemExit('User initialization refused: ' + str(error))
