"""Optional host-provided backing-volume capacity bounds; read-only, no mounts."""
import json
import shutil
import subprocess
from pathlib import Path


def specifications(c):
    rows = c.get('capacity_guards', [])
    if not isinstance(rows, list) or len(rows) > 8:
        raise RuntimeError('Invalid backing-volume capacity guards')
    display = 0
    for row in rows:
        if not isinstance(row, dict) or set(row) - {'path', 'mount_source', 'filesystem', 'minimum_free', 'runtime_capacity'}:
            raise RuntimeError('Invalid backing-volume capacity declaration')
        for key in ('path', 'mount_source', 'filesystem'):
            value = row.get(key)
            if not isinstance(value, str) or not value or any(ord(ch) < 32 for ch in value):
                raise RuntimeError('Missing backing-volume identity: ' + key)
        path = Path(row['path'])
        if not path.is_absolute() or '..' in path.parts:
            raise RuntimeError('Backing-volume path must be an absolute mountpoint')
        if type(row.get('minimum_free')) is not int or row['minimum_free'] <= 0:
            raise RuntimeError('Backing-volume reserve must be positive')
        if type(row.get('runtime_capacity', False)) is not bool:
            raise RuntimeError('Invalid runtime capacity selection')
        display += row.get('runtime_capacity', False)
    if display > 1:
        raise RuntimeError('Select at most one runtime backing-volume display')
    return rows


def sample(row):
    path = Path(row['path'])
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_dir():
        raise RuntimeError('Backing-volume mountpoint is missing or linked')
    result = subprocess.check_output(['findmnt', '-J', '--mountpoint', str(path),
                                      '-o', 'SOURCE,FSTYPE,TARGET'], text=True, timeout=5)
    mounts = json.loads(result).get('filesystems', [])
    if len(mounts) != 1 or mounts[0].get('source') != row['mount_source'] or mounts[0].get('fstype') != row['filesystem'] or mounts[0].get('target') != str(path):
        raise RuntimeError('Backing-volume mount identity changed')
    usage = shutil.disk_usage(path)
    return {'total': usage.total, 'free': usage.free, 'used': usage.used,
            'accounting': 'host_backing_volume'}


def check(c):
    for row in specifications(c):
        if sample(row)['free'] < row['minimum_free']:
            raise RuntimeError('Backing volume free space below safety reserve')


def runtime_disk(c):
    row = next((r for r in specifications(c) if r.get('runtime_capacity')), None)
    return sample(row) if row else None
