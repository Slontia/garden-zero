#!/usr/bin/env python3
"""Prepare a supported Linux user host interactively; never format, mount or restart Docker."""
import sys
sys.dont_write_bytecode = True
import argparse
import fcntl
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'lib'))
from nas_prerequisites import storage, require
from nas_host_platform import profile, packages



def run(args):
    subprocess.run([str(arg) for arg in args], check=True)


def installed(package, manager='apt'):
    if manager == 'dnf':
        return subprocess.run(['rpm', '-q', package], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    result = subprocess.run(['dpkg-query', '-W', '-f=${db:Status-Status}', package],
                            text=True, capture_output=True)
    return result.returncode == 0 and result.stdout == 'installed'


def host_platform():
    host = profile()
    if subprocess.check_output(['ps', '-p', '1', '-o', 'comm='], text=True).strip() != 'systemd':
        raise RuntimeError('Enable systemd in the host/WSL first; no automatic host restart')
    return host


def mappings(username, files=('/etc/subuid', '/etc/subgid')):
    """Retain all existing mappings; allocate only when neither file has this user."""
    rows = []
    found = []
    uid = str(pwd.getpwnam(username).pw_uid)
    for filename in files:
        entries = []
        for line in Path(filename).read_text().splitlines():
            if not line.strip(): continue
            name, start, count = line.split(':')
            start, count = int(start), int(count)
            if start < 0 or count <= 0: raise RuntimeError('Invalid subordinate ID file')
            rows.append((start, start + count))
            if name in (username, uid): entries.append(count)
        found.append(any(size >= 65536 for size in entries))
        if entries and not found[-1]: raise RuntimeError('Existing user mapping too small; explicit migration required')
    if all(found): return None
    if any(found): raise RuntimeError('Partial user mapping; administrator review required')
    start = 100000
    for low, high in sorted(rows):
        if start + 65536 <= low: break
        if start < high: start = high
    if start + 65536 > 2**32 - 1: raise RuntimeError('No free subordinate ID range')
    return start, start + 65535


def register_user(username):
    if os.geteuid() != 0: raise RuntimeError('Internal registration requires administrator privileges')
    account = pwd.getpwnam(username)
    if account.pw_uid == 0 or int(os.environ.get('SUDO_UID', '-1')) != account.pw_uid:
        raise RuntimeError('Registration must target the invoking sudo user')
    host = host_platform()
    # Serialize this tool; usermod also locks its own mapping files.
    fd = os.open('/run/lock/garden-zero-user-prepare.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        span = mappings(username)
        if span:
            sock = Path('/run/user') / str(account.pw_uid) / 'docker.sock'
            if sock.exists() or (Path(account.pw_dir) / '.local/share/docker').exists():
                raise RuntimeError('Existing rootless state without mappings; refusing to change ownership identity')
            value = str(span[0]) + '-' + str(span[1])
            run(['usermod', '--add-subuids', value, '--add-subgids', value, username])
        run([sys.executable, '-B', ROOT / 'tools/host/prepare-rootless-host.py', '--user', username, '--apply'])


def prepare(storage_path, check=False):
    if os.geteuid() == 0: raise RuntimeError('Run as the intended ordinary NAS user without sudo')
    host = host_platform()
    # Fail before changing software when the chosen volume is absent or not authorized.
    info = storage(storage_path)
    subprocess.run(['systemctl', '--user', 'show-environment'], check=True, stdout=subprocess.DEVNULL)
    missing = [p for p in packages(host, info['filesystem']) if not installed(p, host['manager'])]
    fresh_docker = not shutil.which('docker')
    if not fresh_docker and not shutil.which('dockerd-rootless-setuptool.sh'):
        raise RuntimeError('Existing Docker lacks Rootless tools; supplement its original installation rather than reinstall shared Docker')
    print(json.dumps({'platform': host['id'] + ' ' + host['version'], 'storage': info, 'install_dependencies': missing, 'install_docker': fresh_docker,
                      'user': pwd.getpwuid(os.geteuid()).pw_name, 'mounts_or_formats': False,
                      'restart_shared_services': False}, ensure_ascii=False, indent=2))
    if check: return
    if input('准备以上宿主环境？将按需请求 sudo 密码，保留现有服务和数据。[y/N] ').strip().lower() != 'y': return
    if missing:
        if host['manager'] == 'apt':
            run(['sudo', 'apt-get', '-o', 'APT::Update::Error-Mode=any', 'update'])
            run(['sudo', 'apt-get', 'install', '--no-remove', '--no-upgrade', '-y', *missing])
        else:
            run(['sudo', 'dnf', 'install', '-y', *missing])
    if fresh_docker:
        if host['manager'] == 'apt':
            resume = Path('/etc/apt/sources.list.d/docker.sources').exists()
            run(['sudo', 'bash', ROOT / 'tools/host/install-docker-engine.sh', '--resume' if resume else '--install', '--rootless'])
        else:
            run(['sudo', 'bash', ROOT / 'tools/host/install-docker-centos.sh', '--install'])
    run(['sudo', sys.executable, '-B', Path(__file__).resolve(), '--register-user', pwd.getpwuid(os.geteuid()).pw_name])
    run(['systemctl', '--user', 'daemon-reexec'])
    # No restarting existing daemons: their bind mounts may serve other projects.
    active = subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'docker']).returncode == 0
    if not active:
        sock = Path('/run/user') / str(os.geteuid()) / 'docker.sock'
        if sock.exists(): raise RuntimeError('Unmanaged user Docker socket exists; inspect before starting a second daemon')
        if not (Path.home() / '.config/systemd/user/docker.service').exists():
            run(['dockerd-rootless-setuptool.sh', 'install', '--force'])
        run(['systemctl', '--user', 'start', 'docker'])
    require()
    print('Host prerequisites ready. No NAS instance created. Continue with:')
    print('From the repository root, source ./env.sh, then run:')
    print('bash bin/garden setup --instance "$GARDEN_INSTANCE" '
          '--storage "$GARDEN_STORAGE_DIR" --host "$GARDEN_RUNTIME_DIR" '
          '--database-directory "$GARDEN_DATABASE_DIR" --port-offset "$GARDEN_PORT_OFFSET" --deploy')
    print('Existing Docker was not restarted; setup still verifies container mount visibility. Boot-time mount ordering is configured separately.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--storage')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--register-user', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.register_user:
        if args.storage or args.check: parser.error('Internal registration takes no deployment options')
        register_user(args.register_user)
    else:
        if not args.storage: parser.error('--storage is required (already mounted, authorized Btrfs/ext4/XFS directory)')
        prepare(args.storage, args.check)

if __name__ == '__main__':
    try: main()
    except Exception as error: raise SystemExit('Host preparation stopped: ' + str(error) + '\nKeep existing data; resolve the reported issue before retrying.')
