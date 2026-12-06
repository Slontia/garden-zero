#!/usr/bin/env python3
"""Explicit administrator registration of one user's existing Btrfs subvolume.

Check by default. Does not format, mount, chown user data, or install a daemon.
"""
import sys
sys.dont_write_bytecode = True
import argparse
import contextlib
import importlib.util
import json
import os
import pwd
import re
import secrets
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / 'privileged/btrfs-helper.py'
TARGET = Path('/usr/local/libexec/garden-zero-btrfs')
REGISTRY = Path('/etc/garden-zero-btrfs')


def write(path, data, mode=0o600):
    data = data.encode() if isinstance(data, str) else data
    fd, name = tempfile.mkstemp(prefix='.garden-', dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        if path.is_symlink(): raise RuntimeError('Linked installation target')
        os.replace(name, path)
    finally: Path(name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--instance', required=True)
    parser.add_argument('--user', required=True)
    parser.add_argument('--source', required=True)
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--old-block-mib', type=int, default=4096)
    parser.add_argument('--minimum-free-mib', type=int, default=16384)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--enable-accounting', action='store_true')
    args = parser.parse_args()
    if os.geteuid() != 0: raise RuntimeError('Administrator registration requires root')
    if not re.fullmatch('[a-z][a-z0-9-]{0,31}', args.instance): raise RuntimeError('Invalid instance ID')
    account = pwd.getpwnam(args.user)
    if account.pw_uid == 0 or not re.fullmatch('[a-z_][a-z0-9_-]*[$]?', account.pw_name):
        raise RuntimeError('Expected a regular non-root local account')
    if args.old_block_mib < 64 or args.minimum_free_mib < 32: raise RuntimeError('Unsafe space budget')
    source, work = Path(args.source), Path(args.workspace)
    if not source.is_absolute() or not work.is_absolute() or '..' in source.parts or '..' in work.parts:
        raise RuntimeError('Use absolute paths without traversal')
    if work == source or work.is_relative_to(source) or source.is_relative_to(work):
        raise RuntimeError('Checkpoint workspace must be separate from user data')
    spec = importlib.util.spec_from_file_location('capability', SOURCE)
    helper = importlib.util.module_from_spec(spec); spec.loader.exec_module(helper)
    with helper.directory(source) as sourcefd, helper.directory(work.parent) as parentfd:
        if os.fstat(sourcefd).st_uid != account.pw_uid:
            raise RuntimeError('Source subvolume must already belong to the registered user')
        filesystem = helper.filesystem_uuid(sourcefd)
        if helper.filesystem_uuid(parentfd) != filesystem: raise RuntimeError('Workspace must use the same Btrfs filesystem')
        def btrfs(*items):
            return subprocess.check_output([helper.BTRFS, *items], pass_fds=(sourcefd, parentfd), env=helper.ENV, text=True).strip()
        source_ref = f'/proc/self/fd/{sourcefd}'
        fields = {line.split(':', 1)[0].strip(): line.split(':', 1)[1].strip() for line in btrfs('subvolume', 'show', source_ref).splitlines() if ':' in line}
        if btrfs('subvolume', 'list', '-o', source_ref): raise RuntimeError('Nested data subvolumes need separate resource registration')
        record = REGISTRY / (args.instance + '.json')
        wanted = {'schema': 1, 'instance': args.instance, 'uid': account.pw_uid, 'source': str(source),
                  'source_uuid': fields['UUID'], 'filesystem_uuid': filesystem, 'work': str(work),
                  'old_block_budget': args.old_block_mib * 1024**2, 'minimum_free': args.minimum_free_mib * 1024**2}
        if not args.apply:
            print(json.dumps({'mode': 'read_only', 'registration': wanted, 'helper': str(TARGET)}, indent=2)); return
        # Administrator-selected source/work are pinned through setup. Never adopt an existing workspace.
        if record.exists() or record.is_symlink() or work.exists() or work.is_symlink():
            raise RuntimeError('Registration or workspace already exists; inspect instead of overwriting')
        for directory in (TARGET.parent, REGISTRY, Path('/etc/sudoers.d')):
            directory.mkdir(mode=0o755, parents=True, exist_ok=True)
            with helper.directory(directory, protected=True): pass
        if TARGET.exists():
            if TARGET.is_symlink() or TARGET.stat().st_uid != 0 or TARGET.stat().st_mode & 0o022 or TARGET.read_bytes() != SOURCE.read_bytes():
                raise RuntimeError('Installed helper differs or is unsafe; explicit administrator upgrade required')
        grant = Path('/etc/sudoers.d') / ('garden-zero-btrfs-' + args.instance)
        if grant.exists() or grant.is_symlink(): raise RuntimeError('Existing sudo authorization refused')
        text = f'{account.pw_name} ALL=(root) NOPASSWD: {TARGET} {args.instance} *\n'
        with tempfile.NamedTemporaryFile(mode='w', dir='/run', prefix='garden-sudoers-') as validation:
            validation.write(text); validation.flush()
            subprocess.run(['visudo', '-cf', validation.name], check=True, stdout=subprocess.DEVNULL)
        probe = subprocess.run([helper.BTRFS, 'qgroup', 'show', '--raw', source_ref], pass_fds=(sourcefd,), env=helper.ENV, capture_output=True, text=True)
        if probe.returncode:
            if not args.enable_accounting or 'quotas not enabled' not in probe.stderr.lower():
                raise RuntimeError('Accounting unavailable; explicitly prepare it or use --enable-accounting')
            btrfs('quota', 'enable', source_ref)
        btrfs('quota', 'rescan', '-W', source_ref)
        os.mkdir(work.name, mode=0o700, dir_fd=parentfd)
        group = '1/' + str(secrets.randbits(48) + 1)
        active = '0/' + fields['Subvolume ID']
        # Keep using the pinned parent: a user may rename an ancestor during
        # registration. Never reopen the newly privileged directory by pathname.
        with contextlib.ExitStack() as cleanup:
            workfd = os.open(work.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parentfd)
            cleanup.callback(os.close, workfd)
            row = {**wanted, 'state': 'preparing', 'work_inode': os.fstat(workfd).st_ino,
                   'qgroup': group, 'active_group': active}
            write(record, json.dumps(row, indent=2))
            btrfs('qgroup', 'create', group, source_ref)
            btrfs('qgroup', 'assign', '--no-rescan', active, group, source_ref)
            btrfs('quota', 'rescan', '-w', source_ref)
            helper.Capability(row, sourcefd, workfd).budget()
            row['state'] = 'ready'; write(record, json.dumps(row, indent=2))
        if not TARGET.exists(): write(TARGET, SOURCE.read_bytes(), 0o755)
        write(grant, text, 0o440)
        print(json.dumps({'state': 'registered', 'instance': args.instance, 'uid': account.pw_uid,
                          'filesystem': filesystem, 'daemon_installed': False}))


if __name__ == '__main__':
    try: main()
    except Exception as error: raise SystemExit('Btrfs registration refused: ' + str(error))
