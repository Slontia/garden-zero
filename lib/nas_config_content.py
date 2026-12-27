"""Versioned comparison of recovery content, independent of capture timestamps.

Archives remain unchanged recovery payloads. Only comparison omits explicitly
listed observational fields; unknown fields, credentials, ownership and modes
remain significant. No archive member is extracted onto the filesystem.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile

FORMAT = 1
MAXIMUM = 64 * 1024**2

def omit_fields(value, parts, fields):
    if not parts:
        if not isinstance(value, dict):
            raise ValueError('Invalid declared observation object')
        return {k: v for k, v in value.items() if k not in fields}
    first, *rest = parts
    if first == '*':
        if not isinstance(value, list):
            raise ValueError('Invalid declared observation list')
        return [omit_fields(item, rest, fields) for item in value]
    if not isinstance(value, dict):
        raise ValueError('Invalid declared observation path')
    if first not in value:
        return value
    return {**value, first: omit_fields(value[first], rest, fields)}


def content(name, data, observations):
    if name not in observations:
        return data
    value = json.loads(data)
    for pointer, fields in observations[name].items():
        value = omit_fields(value, pointer.split('.'), fields)
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def fingerprint(path, *, maximum=MAXIMUM, observations=None):
    """Return a content identity; reject ambiguous or unbounded archives."""
    if Path(path).stat().st_size > maximum:
        raise ValueError('Configuration archive exceeds comparison budget')
    rows = []
    seen = set()
    total = 0
    with tarfile.open(path, 'r:') as archive:
        for member in archive:
            name = member.name
            parts = PurePosixPath(name)
            if (parts.is_absolute() or '..' in parts.parts or not name or
                    name != parts.as_posix() or name in seen or len(seen) >= 50000):
                raise ValueError('Ambiguous configuration archive member')
            seen.add(name)
            total += member.size
            if member.size < 0 or total > maximum:
                raise ValueError('Configuration content exceeds comparison budget')
            if member.isfile():
                with archive.extractfile(member) as stream:
                    data = stream.read(member.size + 1)
                if len(data) != member.size:
                    raise ValueError('Incomplete configuration archive member')
                digest = hashlib.sha256(content(name, data, observations or {})).hexdigest()
            elif member.isdir():
                digest = None
            elif member.issym() or member.islnk():
                digest = member.linkname
            else:
                raise ValueError('Unsupported configuration archive member')
            rows.append([name, member.type.decode('ascii'), member.mode,
                         member.uid, member.gid, digest])
    value = json.dumps(sorted(rows), separators=(',', ':'), ensure_ascii=True).encode()
    return {'format': FORMAT, 'sha256': hashlib.sha256(value).hexdigest()}
