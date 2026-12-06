#!/usr/bin/env python3
"""Read-only host prerequisites shared by ordinary-user setup.

Never installs software, changes mounts, mutates Docker, or declares
the application deployment ready. Run as the intended instance owner.
"""
import sys
sys.dont_write_bytecode = True
import json
import os
import pwd
import shutil
import stat
import subprocess
from pathlib import Path


def command(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise RuntimeError('Command failed: ' + args[0])
    return result.stdout.strip()


def mapped(filename, uid):
    names = {str(uid), pwd.getpwuid(uid).pw_name}
    for line in Path(filename).read_text().splitlines():
        parts = line.split(':')
        if len(parts) == 3 and parts[0] in names:
            if int(parts[1]) > 0 and int(parts[2]) >= 65536:
                return True
    return False


def storage(path):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise RuntimeError('Use an absolute storage path without traversal')
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise RuntimeError('Linked storage paths are not accepted')
    if not path.is_dir() or not os.access(path, os.R_OK | os.W_OK | os.X_OK):
        raise RuntimeError('Storage must be an accessible, writable directory')
    rows = json.loads(command(['findmnt', '-J', '--target', str(path), '-o',
                              'TARGET,FSTYPE,UUID,OPTIONS']))['filesystems']
    if len(rows) != 1:
        raise RuntimeError('Ambiguous storage filesystem')
    row = rows[0]
    if row.get('fstype') not in ('btrfs', 'ext4', 'xfs') or not row.get('uuid'):
        raise RuntimeError('An existing Btrfs/ext4/XFS filesystem with UUID is required')
    if 'rw' not in row.get('options', '').split(','):
        raise RuntimeError('Storage filesystem is read-only')
    # No physical-device, PARTUUID, top-level mount or SSD requirement.
    return {'path': str(path), 'filesystem': row['fstype'], 'filesystem_uuid': row['uuid'],
            'mount': row['target'], 'free_bytes': shutil.disk_usage(path).free,
            'scope': 'path access only; subvolume operations not exercised'}


def docker(uid):
    # Deliberately ignore DOCKER_HOST/context: never fall back to root Docker.
    runtime = Path('/run/user') / str(uid)
    sock = runtime / 'docker.sock'
    if runtime.is_symlink() or runtime.stat().st_uid != uid:
        raise RuntimeError('Invalid user runtime directory')
    if sock.is_symlink():
        raise RuntimeError('Linked Docker socket refused')
    info = sock.stat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != uid:
        raise RuntimeError('Rootless Docker socket missing or owned by another user')
    endpoint = 'unix://' + str(sock)
    args = ['docker', '--host', endpoint]
    details = json.loads(command(args + ['info', '--format', '{{json .}}']))
    security = details.get('SecurityOptions') or []
    if not any(x == 'name=rootless' or x.startswith('name=rootless,') for x in security):
        raise RuntimeError('Daemon is not rootless; docker-group access is insufficient')
    if str(details.get('CgroupVersion')) != '2' or details.get('CgroupDriver') != 'systemd':
        raise RuntimeError('Rootless resource controls require cgroup v2 and systemd')
    command(args + ['compose', 'version'])
    return {'endpoint': endpoint, 'rootless': True,
            'scope': 'daemon configuration only; effective limits need live acceptance'}


def inspect(data_path=None):
    uid = os.geteuid()
    if uid == 0:
        raise RuntimeError('Run as the intended NAS user, without sudo')
    checks = []
    def check(name, callback):
        try:
            value = callback()
            if value is False:
                raise RuntimeError('Prerequisite not satisfied')
            checks.append({'name': name, 'state': 'pass', 'detail': value})
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
            checks.append({'name': name, 'state': 'blocked', 'detail': str(error)})
    for executable in ('docker', 'dockerd-rootless-setuptool.sh', 'newuidmap',
                       'newgidmap', 'findmnt', 'systemctl', 'systemd-run'):
        check('executable:' + executable, lambda x=executable: shutil.which(x) or False)
    for filename in ('/etc/subuid', '/etc/subgid'):
        check(filename, lambda f=filename: mapped(f, uid))
    check('user-systemd', lambda: command(['systemctl', '--user', 'show-environment']) is not None)
    def delegation():
        group = command(['systemctl', 'show', f'user@{uid}.service', '--property=ControlGroup', '--value'])
        root = Path('/sys/fs/cgroup')
        path = (root / group.lstrip('/')).resolve()
        if not group or path == root or not path.is_relative_to(root):
            raise RuntimeError('User manager cgroup not found')
        available = set((path / 'cgroup.controllers').read_text().split())
        missing = {'cpu', 'memory', 'io', 'pids'} - available
        if missing: raise RuntimeError('Host must delegate controllers: ' + ', '.join(sorted(missing)))
        return sorted(available)
    check('user-resource-delegation', delegation)
    check('rootless-docker', lambda: docker(uid))
    if data_path:
        check('storage-path', lambda: storage(data_path))
    return {'mode': 'read_only', 'uid': uid, 'checks': checks,
            'state': 'blocked' if any(x['state'] == 'blocked' for x in checks) else 'prerequisites_checked',
            'deployment_ready': False,
            'remaining': ['service deployment and readiness', 'restricted backup helper',
                          'effective resource limits', 'isolated full deployment acceptance']}


def require():
    """Fail before initialization or deployment mutates the instance."""
    report = inspect()
    blocked = [row for row in report['checks'] if row['state'] == 'blocked']
    if blocked:
        raise RuntimeError('Host prerequisites failed:\n' + '\n'.join(
            '  ' + row['name'] + ': ' + str(row['detail']) for row in blocked))
    return report
