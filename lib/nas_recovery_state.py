"""Persist recovery intent and storage-validation receipts."""
import json,time
from pathlib import Path
from nas_mirror import atomic

def read(path,default):
 return json.loads(path.read_text()) if path.is_file() else default

def manual_started(c, services):
    state = Path(c['host']) / 'state'
    atomic(state / 'recovery-control.json', {'enabled': True})
    path = state / 'container-recovery.json'
    value = read(path, {'services': {}})
    for service in services:
        value['services'].pop(service, None)
    atomic(path, value)

def pause(c):
    atomic(Path(c['host']) / 'state/recovery-control.json', {'enabled': False})

def record_storage_validation(c, validated_at=None):
    atomic(Path(c['host']) / 'state/storage-validation.json', {
        'image': str(Path(c['image']).resolve()), 'image_uuid': c['image_uuid'],
        'validated_at': time.time() if validated_at is None else validated_at, 'method': 'offline_readonly_fsck',
    })
