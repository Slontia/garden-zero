"""Read-only database storage identity checks, independent of lifecycle orchestration."""
import json
import subprocess
from pathlib import Path
from nas_runtime import user_mode


def output(args):
    return subprocess.check_output([str(value) for value in args], text=True).strip()


def verify(c):
    if user_mode(c):
        from nas_user_storage import verify_database
        return verify_database(c)
    point = Path(c['mount'])
    if not point.is_dir() or subprocess.run(['mountpoint', '-q', str(point)]).returncode:
        raise RuntimeError('Database mount missing; refusing empty-directory fallback')
    info = json.loads(output(['findmnt', '-J', '-o', 'SOURCE,FSTYPE,UUID', '--target', c['mount']]))['filesystems'][0]
    if info['fstype'] != 'ext4' or info['uuid'] != c['image_uuid']:
        raise RuntimeError('Database filesystem/UUID mismatch')
    source = info['source']
    backing = output(['losetup', '-n', '-O', 'BACK-FILE', source])
    if Path(backing).resolve() != Path(c['image']).resolve():
        raise RuntimeError('Database loop backing file mismatch')
    return source
