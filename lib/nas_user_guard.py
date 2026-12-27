"""User-owned database log cursor and filesystem guard; no kernel-log privilege."""
import json
import fcntl
import os
import re
import stat
import shutil
from pathlib import Path
from nas_mirror import atomic

FAULT = re.compile(r'Input/output error|Read-only file system|could not fsync|PANIC:|invalid page in block|checksum verification failed|No space left on device', re.I)
LIMIT = 1024 * 1024


def scan(path, previous, budget=LIMIT):
    """Bounded JSON log scan. Rotation/gaps are incidents, not silent resets."""
    path = Path(path)
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise RuntimeError('Linked database log refused')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode): raise RuntimeError('Database log is not a regular file')
        identity = [info.st_dev, info.st_ino]
        offset = previous.get('offset', 0)
        if previous and (previous.get('identity') != identity or info.st_size < offset):
            raise RuntimeError('Database log continuity lost; storage review required')
        stream.seek(offset)
        block = stream.read(budget + 1)
        if len(block) > budget:
            raise RuntimeError('Database log backlog exceeds safety budget; storage review required')
        end = block.rfind(b'\n') + 1
        for line in block[:end].splitlines():
            entry = json.loads(line)
            if FAULT.search(str(entry.get('log', ''))):
                return previous, '数据库日志报告存储或完整性错误，请检查日志后恢复'
        return {'identity': identity, 'offset': offset + end}, None


def scan_retained(path, previous, retained=3):
    """Follow retained Docker json-file generations without skipping unread tails."""
    if type(retained) is not int or not 1 <= retained <= 10:
        raise RuntimeError('Unsupported database log retention')
    path = Path(path)
    paths = [Path(str(path) + '.' + str(i)) for i in range(retained - 1, 0, -1)] + [path]
    before = []
    for candidate in paths:
        if candidate.is_symlink(): raise RuntimeError('Linked database log refused')
        try: info = candidate.stat()
        except FileNotFoundError: continue
        before.append((candidate, [info.st_dev, info.st_ino]))
    if not before or before[-1][0] != path:
        raise RuntimeError('Current database log missing')
    if not previous and len(before) > 1:
        raise RuntimeError('Existing rotated logs need an audited initial cursor')
    start = 0
    if previous:
        matches = [i for i, (_, ident) in enumerate(before) if ident == previous['identity']]
        if len(matches) != 1:
            raise RuntimeError('Database log continuity lost; retained generation missing')
        start = matches[0]
    chosen = [candidate for candidate, _ in before[start:]]
    if chosen != paths[paths.index(chosen[0]):]:
        raise RuntimeError('Database log continuity lost; retained generation gap')
    remaining = LIMIT
    cursor = previous
    for i, (candidate, ident) in enumerate(before[start:], start=start):
        old = previous if i == start else {}
        cursor, fault = scan(candidate, old, remaining)
        if fault: return previous, fault
        if cursor['identity'] != ident:
            raise RuntimeError('Database log rotated during scan; retry required')
        remaining -= cursor['offset'] - old.get('offset', 0)
        if candidate != path and cursor['offset'] != candidate.stat().st_size:
            raise RuntimeError('Incomplete retained database log; storage review required')
    # Do not commit a cursor if files were renamed/deleted during the scan.
    for candidate, ident in before[start:]:
        try: info = candidate.stat()
        except FileNotFoundError:
            raise RuntimeError('Database log rotated during scan; retry required') from None
        if [info.st_dev, info.st_ino] != ident:
            raise RuntimeError('Database log rotated during scan; retry required')
    return cursor, None


def check(c):
    # Recovery and periodic checks may run concurrently, even in different processes.
    # Serialize the entire read/scan/commit, not only the atomic rename.
    path = Path(c['host']) / 'state/user-database-log-cursor.lock'
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        return _check(c)


def _check(c):
    from nas_runtime import docker
    from nas_commands import output
    from nas_volume import volume,verify_mount
    from nas_namespace import verify
    verify(c)
    volume(c); verify_mount(c)
    if shutil.disk_usage(c['mount']).free < 1024 ** 3:
        raise RuntimeError('Database free space below safety reserve')
    from nas_namespace import DaemonUnavailable
    import subprocess
    try:
        rows = json.loads(output(docker(c) + ['inspect', c['project'] + '-database-1']))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise DaemonUnavailable('Database container inspection is unavailable') from error
    row = rows[0]
    if row['HostConfig']['LogConfig']['Type'] != 'json-file':
        raise RuntimeError('User storage guard requires a readable json-file database log')
    path = Path(c['host']) / 'state/user-database-log-cursor.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    if previous and previous.get('container') != row['Id']:
        raise RuntimeError('Database container changed; verify previous log before resetting its cursor')
    options = row['HostConfig']['LogConfig'].get('Config', {})
    if str(options.get('compress', 'false')).lower() != 'false':
        raise RuntimeError('Compressed database logs require a supported reader')
    retained = int(options.get('max-file', '1'))
    for attempt in range(2):
        try:
            cursor, fault = scan_retained(row['LogPath'], previous.get('cursor', {}), retained)
            break
        except RuntimeError as error:
            if attempt or 'rotated during scan' not in str(error): raise
    if not fault:
        atomic(path, {'container': row['Id'], 'cursor': cursor})
    return fault
