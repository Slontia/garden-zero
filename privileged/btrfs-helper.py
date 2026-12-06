#!/usr/bin/python3 -I
"""Root-owned, on-demand Btrfs capability. No imports from NAS/user directories.

Installed separately; the repository copy must never appear in sudoers.
All paths and ownership come from root-protected registrations. Request IDs do
not select arbitrary paths. The caller retains stdin during streaming; EOF
requests cancellation of this helper's child only.
"""
import argparse
import contextlib
import fcntl
import json
import os
import re
import select
import signal
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path

REGISTRY = Path('/etc/garden-zero-btrfs')
ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'}
BTRFS = '/usr/bin/btrfs'


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch('[a-f0-9]{32}', value):
        raise RuntimeError('Invalid checkpoint ID')
    return value


@contextlib.contextmanager
def directory(path, protected=False):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts or path == Path('/'):
        raise RuntimeError('Invalid registered path')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
            if protected:
                info = os.fstat(fd)
                if info.st_uid != 0 or info.st_mode & 0o022:
                    raise RuntimeError('Registration directory is not root protected')
        yield fd
    finally:
        os.close(fd)


def registration(name, uid):
    if not re.fullmatch('[a-z][a-z0-9-]{0,31}', name):
        raise RuntimeError('Invalid instance ID')
    with directory(REGISTRY, protected=True) as parent:
        fd = os.open(name + '.json', os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(fd) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size > 16384:
                raise RuntimeError('Unsafe registration file')
            row = json.load(stream)
    if row.get('schema') != 1 or row.get('state') != 'ready' or row.get('uid') != uid or row.get('instance') != name:
        raise RuntimeError('Instance is not authorized for this caller')
    if not re.fullmatch('1/[1-9][0-9]{0,15}', row.get('qgroup', '')):
        raise RuntimeError('Invalid registered accounting group')
    return row


def filesystem_uuid(fd):
    # BTRFS_IOC_FS_INFO is _IOR(0x94, 31, struct btrfs_ioctl_fs_info_args[1024]).
    data = bytearray(1024)
    fcntl.ioctl(fd, 0x8400941f, data, True)
    return str(uuid.UUID(bytes=bytes(data[16:32])))


class Capability:
    def __init__(self, row, source, work):
        self.row, self.source, self.work = row, source, work
        self.fds = (source, work)
        self.source_path = f'/proc/self/fd/{source}'
        self.work_path = f'/proc/self/fd/{work}'
        info = os.fstat(work)
        if info.st_uid != 0 or info.st_mode & 0o077 or info.st_ino != row['work_inode']:
            raise RuntimeError('Checkpoint directory identity or protection changed')
        if filesystem_uuid(source) != row['filesystem_uuid'] or filesystem_uuid(work) != row['filesystem_uuid']:
            raise RuntimeError('Filesystem identity changed')
        if self.fields(self.source_path).get('UUID') != row['source_uuid']:
            raise RuntimeError('Source subvolume identity changed')

    def run(self, args):
        result = subprocess.run([BTRFS, *args], pass_fds=self.fds, env=ENV,
                                capture_output=True, text=True, timeout=120)
        if result.returncode:
            raise RuntimeError('Btrfs operation failed: ' + ' '.join(args[:2]))
        return result

    def fields(self, path):
        text = self.run(['subvolume', 'show', path]).stdout
        return {
            line.split(':', 1)[0].strip(): line.split(':', 1)[1].strip()
            for line in text.splitlines() if ':' in line}

    @contextlib.contextmanager
    def checkpoint(self, ident):
        name = 's-' + identifier(ident)
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self.work)
        old = self.fds
        try:
            self.fds = (*old, fd)
            path = f'/proc/self/fd/{fd}'
            fields = self.fields(path)
            if self.run(['property', 'get', '-ts', path, 'ro']).stdout.strip() != 'ro=true':
                raise RuntimeError('Checkpoint is not read-only')
            if fields.get('Parent UUID') != self.row['source_uuid']:
                raise RuntimeError('Checkpoint belongs to a different source')
            yield path, {'snapshot_uuid': fields['UUID'], 'source_uuid': fields['Parent UUID'],
                         'creation_generation': int(fields['Gen at creation']),
                         'filesystem_uuid': self.row['filesystem_uuid'], 'protocol': 1,
                         'kernel': os.uname().release, 'tools': self.run(['--version']).stdout.strip()}
        finally:
            self.fds = old; os.close(fd)

    def source_info(self):
        if self.run(['subvolume', 'list', '-o', self.source_path]).stdout.strip():
            raise RuntimeError('Nested subvolumes are not registered for backup')
        fields = self.fields(self.source_path)
        return {'uuid': fields['UUID'], 'generation': int(fields['Generation'])}

    def budget(self):
        result = self.run(['qgroup', 'show', '--raw', self.source_path])
        if 'inconsistent' in result.stderr.lower() or 'rescan' in result.stderr.lower():
            raise RuntimeError('Host must reconcile snapshot accounting')
        rows = {}
        for line in result.stdout.splitlines():
            parts = line.split()
            if parts and re.fullmatch('[0-9]+/[0-9]+', parts[0]):
                rows[parts[0]] = {'referenced': int(parts[1]), 'exclusive': int(parts[2])}
        group = rows[self.row['qgroup']]
        active = rows[self.row['active_group']]
        usage = os.fstatvfs(self.work)
        free = usage.f_bavail * usage.f_frsize
        old = max(0, group['referenced'] - active['referenced'])
        if old > self.row['old_block_budget'] or free < self.row['minimum_free']:
            raise RuntimeError('Snapshot space budget exceeded')
        return {**group, 'active_referenced': active['referenced'], 'old_bytes': old, 'free': free,
                'old_block_budget': self.row['old_block_budget'], 'minimum_free': self.row['minimum_free'],
                'qgroup': self.row['qgroup']}

    def operation(self, action, ident=None, parent=None, expected_uuid=None, parent_uuid=None):
        if action == 'limits':
            return {key: self.row[key] for key in ('qgroup', 'old_block_budget', 'minimum_free')}
        if action == 'source': return self.source_info()
        if action == 'budget': return self.budget()
        if action == 'resources':
            devices = []
            # filesystem show accepts a mountpoint/UUID, not an arbitrary
            # subvolume or /proc/self/fd path. The registered UUID was already
            # checked against both pinned directory descriptors above.
            text = self.run(['filesystem', 'show', '--raw', '--mounted', self.row['filesystem_uuid']]).stdout
            if re.findall(r'uuid:\s*([a-f0-9-]{36})', text) != [self.row['filesystem_uuid']]:
                raise RuntimeError('Storage device filesystem identity changed')
            for line in text.splitlines():
                if ' path ' not in line: continue
                path = Path(line.split(' path ', 1)[1].strip()).resolve()
                if not stat.S_ISBLK(path.stat().st_mode): raise RuntimeError('Storage device unavailable')
                sysdev = (Path('/sys/class/block') / path.name).resolve()
                disk = Path('/dev') / (sysdev.parent.name if (sysdev / 'partition').exists() else sysdev.name)
                if not stat.S_ISBLK(disk.stat().st_mode): raise RuntimeError('I/O accounting device unavailable')
                devices.append(str(disk))
            if not devices: raise RuntimeError('No storage I/O devices identified')
            return {'io_devices': sorted(set(devices))}
        name = 's-' + identifier(ident)
        if action == 'exists':
            try:
                with self.checkpoint(ident): return {'exists': True}
            except FileNotFoundError: return {'exists': False}
        if action == 'create':
            self.source_info(); self.budget()
            names = os.listdir(self.work)
            if len([x for x in names if x.startswith('s-')]) >= 8:
                raise RuntimeError('Checkpoint count budget reached')
            if name in names: raise RuntimeError('Checkpoint already exists')
            self.run(['subvolume', 'snapshot', '-r', '-i', self.row['qgroup'],
                      self.source_path, self.work_path + '/' + name])
        with self.checkpoint(ident) as (path, metadata):
            if action in ('info', 'create'): return metadata
            if action == 'delete':
                if metadata['snapshot_uuid'] != expected_uuid:
                    raise RuntimeError('Checkpoint UUID changed')
                # Workspace is root-only and this invocation holds its exclusive lock.
                self.run(['subvolume', 'delete', self.work_path + '/' + name])
                return {'deleted': ident}
            if action == 'send':
                if metadata['snapshot_uuid'] != expected_uuid:
                    raise RuntimeError('Stream checkpoint UUID changed')
                self.budget()
                with contextlib.ExitStack() as stack:
                    args = ['/usr/bin/nice', '-n', '19', '/usr/bin/ionice', '-c', '3', BTRFS, 'send', '--proto', '1']
                    if parent:
                        previous, previous_metadata = stack.enter_context(self.checkpoint(parent))
                        if previous_metadata['snapshot_uuid'] != parent_uuid:
                            raise RuntimeError('Stream parent UUID changed')
                        args += ['-p', previous]
                    self.stream(args + [path])
                return None
        raise RuntimeError('Unsupported operation')

    def stream(self, args):
        if os.isatty(0): raise RuntimeError('Streaming requires a caller-owned cancellation pipe')
        child = subprocess.Popen(args, pass_fds=self.fds, env=ENV, start_new_session=True,
                                 stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
        started = time.monotonic()
        try:
            while child.poll() is None:
                readable, _, _ = select.select([sys.stdin.buffer, child.stderr], [], [], .25)
                if sys.stdin.buffer in readable:
                    # EOF or a cancellation byte, never interpret commands here.
                    os.read(0, 1)
                    raise RuntimeError('Backup caller cancelled or disconnected')
                if child.stderr in readable: os.read(child.stderr.fileno(), 4096)
                if time.monotonic() - started > 86400:
                    raise RuntimeError('Backup helper time budget exhausted')
            if child.returncode: raise RuntimeError('Btrfs stream failed')
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
                try: child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL); child.wait()
            child.stderr.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('instance')
    parser.add_argument('action', choices=['source', 'budget', 'limits', 'resources', 'exists', 'info', 'create', 'delete', 'send'])
    parser.add_argument('--checkpoint')
    parser.add_argument('--parent')
    parser.add_argument('--expected-uuid')
    parser.add_argument('--parent-uuid')
    args = parser.parse_args()
    if os.geteuid() != 0: raise RuntimeError('Requires the separately installed privileged capability')
    uid = int(os.environ.get('SUDO_UID', '-1'))
    if uid <= 0: raise RuntimeError('Requires an authorized non-root sudo caller')
    row = registration(args.instance, uid)
    os.umask(0o077)
    with directory(row['source']) as source, directory(row['work']) as work:
        capability = Capability(row, source, work)
        if args.action in ('source', 'budget', 'limits', 'resources', 'exists', 'info'):
            print(json.dumps(capability.operation(args.action, args.checkpoint)))
            return
        # Serialize create/delete/send only within this registered instance.
        lock = os.open('.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=work)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = capability.operation(args.action, args.checkpoint, args.parent, args.expected_uuid, args.parent_uuid)
            if result is not None: print(json.dumps(result))
        finally: os.close(lock)


if __name__ == '__main__':
    try: main()
    except Exception as error: raise SystemExit('Btrfs capability refused: ' + str(error))
