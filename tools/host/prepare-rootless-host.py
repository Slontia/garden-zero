#!/usr/bin/env python3
"""Optional one-time user-manager delegation. No disks, sudoers or NAS data edits.

Read-only by default. --apply requires root and reloads unit definitions, but
never restarts the user manager, WSL, Docker or existing application services.
"""
import sys
sys.dont_write_bytecode = True
import argparse
import json
import os
import pwd
import stat
import subprocess
import tempfile
from pathlib import Path

CONTROLLERS = frozenset(('cpu', 'cpuset', 'io', 'memory', 'pids'))
TEXT = '# Garden Zero: host resource delegation, no NAS daemon\n[Service]\nDelegate=cpu cpuset io memory pids\n'


def plan(username):
    account = pwd.getpwnam(username)
    if account.pw_uid == 0:
        raise RuntimeError('Choose a non-root instance owner')
    path = Path('/etc/systemd/system') / f'user@{account.pw_uid}.service.d/50-garden-zero-delegate.conf'
    return account.pw_uid, path


def write(path, text):
    # Refuse linked or user-writable ancestors before installing root configuration.
    for ancestor in (path.parent, *path.parent.parents):
        if ancestor.is_symlink(): raise RuntimeError('Linked host configuration directory')
        if ancestor.exists():
            st = ancestor.stat()
            if st.st_uid != 0 or st.st_mode & 0o022:
                raise RuntimeError('Host configuration directory is not root protected')
    if path.is_symlink(): raise RuntimeError('Linked delegation configuration')
    if path.exists():
        st = path.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise RuntimeError('Existing delegation file is not root protected')
        if path.read_text() != text:
            raise RuntimeError('Existing delegation file differs; review it manually')
        return False
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.garden-delegate-', dir=path.parent)
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, 'w') as stream:
            stream.write(text); stream.flush(); os.fsync(stream.fileno())
        # Exclusive publish: never overwrite a file created since the checks.
        os.link(temporary, path, follow_symlinks=False)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def effective(uid):
    command = ['systemctl', 'show', f'user@{uid}.service', '--property=ControlGroup', '--value']
    group = subprocess.check_output(command, text=True, timeout=10).strip()
    root = Path('/sys/fs/cgroup')
    path = (root / group.lstrip('/')).resolve()
    if not group or path == root or not path.is_relative_to(root):
        return []
    return sorted((path / 'cgroup.controllers').read_text().split())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--user', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    uid, path = plan(args.user)
    if args.apply:
        if os.geteuid() != 0: raise RuntimeError('--apply requires administrator privileges')
        write(path, TEXT)
        subprocess.run(['systemctl', 'daemon-reload'], check=True)
    current = effective(uid)
    print(json.dumps({'mode': 'applied' if args.apply else 'read_only', 'uid': uid,
                      'path': str(path), 'content': TEXT, 'effective_controllers': current,
                      'user_manager_restart_required': not CONTROLLERS.issubset(current),
                      'services_restarted': False,
                      'note': 'Controller visibility is not enforcement. As the target user, run systemctl --user daemon-reexec after changed delegation, then verify actual task limits. Restarting the manager is a separate disruptive operation.'}, indent=2))


if __name__ == '__main__':
    try: main()
    except Exception as error: raise SystemExit('Host preparation refused: ' + str(error))
