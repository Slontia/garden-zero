"""Verify host-managed Linux storage; never mount or unmount a filesystem."""
import json
import os
import subprocess
import fcntl
import struct
import uuid
import stat
import tempfile
from pathlib import Path


def verify_private_storage(path):
    """Probe a fresh empty directory before initialization writes credentials."""
    directory = Path(tempfile.mkdtemp(prefix='.garden-permissions-', dir=path))
    probe = directory / 'probe'
    fd = None
    try:
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        for item, mode in ((directory.stat(), 0o700), (os.fstat(fd), 0o600)):
            if item.st_uid != os.geteuid() or stat.S_IMODE(item.st_mode) != mode:
                raise RuntimeError('Runtime storage must preserve private Linux file permissions; '
                                   'choose a Linux filesystem or a host-prepared metadata mount')
    finally:
        if fd is not None:
            os.close(fd)
            probe.unlink()
        directory.rmdir()


def subvolume(path):
    # Linux UAPI btrfs_ioctl_get_subvol_info_args (64-bit ABI): unlike
    # `btrfs subvolume show`, this does not also enumerate privileged snapshots.
    # https://github.com/torvalds/linux/blob/master/include/uapi/linux/btrfs.h
    if struct.calcsize('P') != 8: raise RuntimeError('64-bit Linux Btrfs ABI required')
    filesystem(path)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(fd).st_ino != 256: raise RuntimeError('Data path must be a subvolume root')
        data = bytearray(504)
        fcntl.ioctl(fd, 0x81f8943c, data, True)
        return {'UUID': str(uuid.UUID(bytes=bytes(data[296:312]))),
                'Generation': struct.unpack_from('=Q', data, 280)[0]}
    finally: os.close(fd)


def filesystem(path):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts or any(p.is_symlink() for p in (path, *path.parents)):
        raise RuntimeError('Storage path must be absolute and not linked')
    if not path.is_dir():
        raise RuntimeError('Storage directory missing; refusing empty replacement')
    rows = json.loads(subprocess.check_output(['findmnt', '-J', '--target', str(path),
                                             '-o', 'TARGET,FSTYPE,UUID,OPTIONS'], text=True))['filesystems']
    if len(rows) != 1:
        raise RuntimeError('Ambiguous storage filesystem')
    row = rows[0]
    if not row.get('uuid') or row.get('fstype') not in ('btrfs', 'ext4', 'xfs'):
        raise RuntimeError('Identifiable native Linux filesystem required')
    if 'rw' not in row.get('options', '').split(','):
        raise RuntimeError('Storage is read-only')
    return row


def verify_data(c):
    spec = c['data_storage']
    if spec.get('driver') not in ('btrfs-path', 'directory'):
        raise RuntimeError('Expected registered host-managed data path')
    row = filesystem(c['data'])
    expected_fs = 'btrfs' if spec['driver'] == 'btrfs-path' else spec.get('filesystem')
    if expected_fs not in ('btrfs', 'ext4', 'xfs') or row['fstype'] != expected_fs or row['uuid'] != spec['uuid']:
        raise RuntimeError('Data filesystem identity changed')
    if spec['driver'] == 'btrfs-path':
        if subvolume(c['data']).get('UUID') != spec['subvolume_uuid']:
            raise RuntimeError('Data subvolume identity changed')
    else:
        info = Path(c['data']).stat()
        if info.st_ino != spec.get('inode') or info.st_uid != spec.get('owner_uid') or info.st_uid != os.geteuid():
            raise RuntimeError('Data directory identity or owner changed')
    return row


def verify_database(c):
    spec = c['database_storage']
    path = Path(spec['path'])
    if spec.get('driver') != 'directory' or path != Path(c['mount']):
        raise RuntimeError('Expected registered database directory')
    row = filesystem(path)
    info = path.stat()
    if row['uuid'] != spec['uuid'] or info.st_ino != spec['inode']:
        raise RuntimeError('Database directory identity changed')
    if info.st_uid != os.geteuid():
        raise RuntimeError('Database parent must belong to instance owner')
    return str(path)


def verify_container_paths(c, image):
    """Rootless mount namespaces may predate a host mount. Never accept that view."""
    from nas_runtime import docker
    paths = [Path(c['data']), Path(c['mount'])]
    expected = [[p.stat().st_dev, p.stat().st_ino] for p in paths]
    args = docker(c) + ['run', '--rm', '--network', 'none', '--read-only',
                       '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                       '--user', '0:0', '--memory', '64m', '--cpus', '0.2']
    for i, path in enumerate(paths):
        args += ['--mount', f'type=bind,source={path},target=/probe{i},readonly']
    script = 'import os,json;print(json.dumps([[os.stat(p).st_dev,os.stat(p).st_ino] for p in ("/probe0","/probe1")]))'
    observed = json.loads(subprocess.check_output(args + ['--entrypoint', 'python', image, '-c', script], text=True, timeout=45))
    if observed != expected:
        raise RuntimeError('Rootless Docker sees different storage mounts; host must prepare mount propagation before starting Docker')
