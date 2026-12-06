"""Record the actual rootless daemon ID mappings; never guess subuid ranges."""
import socket
import stat
import struct
from pathlib import Path


class DaemonUnavailable(RuntimeError):
    """The daemon cannot be inspected; this is not evidence of disk corruption."""


def parse(text):
    rows = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) != 3 or any(not item.isdecimal() for item in fields):
            raise RuntimeError('Invalid user namespace mapping')
        inner, outer, count = map(int, fields)
        if count <= 0 or max(inner + count, outer + count) > 2**32 - 1:
            raise RuntimeError('Invalid user namespace range')
        rows.append([inner, outer, count])
    if not rows or len(rows) > 340:
        raise RuntimeError('Missing or oversized user namespace mapping')
    for column in (0, 1):
        ordered = sorted(rows, key=lambda row: row[column])
        if any(a[column] + a[2] > b[column] for a, b in zip(ordered, ordered[1:])):
            raise RuntimeError('Overlapping user namespace ranges')
    return sorted(rows)


def mapped(value, rows, *, inverse=False):
    if type(value) is not int or value < 0:
        raise RuntimeError('Invalid POSIX identity')
    source, target = (1, 0) if inverse else (0, 1)
    for row in rows:
        if row[source] <= value < row[source] + row[2]:
            return row[target] + value - row[source]
    raise RuntimeError('POSIX identity is outside the registered namespace')


def validate(value):
    if not isinstance(value, dict) or set(value) != {'format', 'uid_map', 'gid_map'} or type(value['format']) is not int or value['format'] != 1:
        raise RuntimeError('Unsupported POSIX namespace record')
    result = {'format': 1}
    for key in ('uid_map', 'gid_map'):
        rows = value[key]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 340:
            raise RuntimeError('Invalid POSIX namespace ranges')
        if any(not isinstance(row, list) or len(row) != 3 or any(type(n) is not int for n in row) for row in rows):
            raise RuntimeError('Invalid POSIX namespace range values')
        result[key] = parse('\n'.join(' '.join(map(str, row)) for row in rows))
        mapped(0, result[key])
    if mapped(0, result['uid_map']) == 0:
        raise RuntimeError('Rootless namespace must not map its root to host root')
    return result


def inspect(uid):
    if type(uid) is not int or uid <= 0:
        raise RuntimeError('Expected a non-root daemon owner')
    path = Path('/run/user') / str(uid) / 'docker.sock'
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise RuntimeError('Linked rootless Docker endpoint')
    try:
        info = path.stat()
    except FileNotFoundError as error:
        raise DaemonUnavailable('Rootless Docker endpoint is unavailable') from error
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != uid:
        raise RuntimeError('Rootless Docker endpoint owner changed')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5)
        try:
            connection.connect(str(path))
        except (FileNotFoundError, ConnectionError, TimeoutError) as error:
            raise DaemonUnavailable('Rootless Docker connection is unavailable') from error
        pid, owner, _ = struct.unpack('3i', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if pid <= 1 or owner != uid:
            raise RuntimeError('Rootless Docker peer identity changed')
        process = Path('/proc') / str(pid)
        try:
            before = (process / 'stat').read_text()
            result = {'format': 1, 'uid_map': parse((process / 'uid_map').read_text()),
                      'gid_map': parse((process / 'gid_map').read_text())}
            after = (process / 'stat').read_text()
        except FileNotFoundError as error:
            raise DaemonUnavailable('Rootless Docker process exited during inspection') from error
        # stat's starttime is after the parenthesized process name (which may contain spaces).
        start = lambda text: text.rsplit(')', 1)[1].split()[19]
        if start(before) != start(after):
            raise RuntimeError('Rootless Docker process changed during inspection')
        if mapped(0, result['uid_map']) != uid:
            raise RuntimeError('Docker peer does not use the expected rootless namespace')
        return validate(result)


def verify(c):
    expected = c.get('execution', {}).get('namespace')
    if not expected:
        raise RuntimeError('Ownership namespace is not registered; explicit deployment preparation required')
    expected = validate(expected)
    actual = inspect(c['execution']['uid'])
    if actual != expected:
        raise RuntimeError('Rootless UID/GID mappings changed; explicit ownership migration required')
    return actual
