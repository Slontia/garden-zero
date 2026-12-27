"""Bounded local evidence for backup coverage; no cloud reads in status requests."""
import datetime
import json
import time
import subprocess
from pathlib import Path
from nas_backup_control import save

RESOURCES = ('data', 'database', 'configuration')


def timestamp(value):
    try:
        parsed = datetime.datetime.fromisoformat(value)
        return value if parsed.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def read(c, name):
    path = Path(c['host']) / 'state' / name
    try:
        if path.is_symlink() or path.stat().st_size > 2 * 1024**2: return {}
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError): return {}


def capture_time(resource, ident, producer, state):
    if resource == 'data':
        point = state.get('checkpoints', {}).get(ident, {})
        if point.get('snapshot_uuid') != producer.get('snapshot_uuid'): return None
        return timestamp(point.get('created'))
    return timestamp(producer.get('captured_at') or producer.get('capture_started_at'))


def committed(resource, manifest, state):
    return {'commit': manifest['id'], 'captured_at': capture_time(resource, manifest['id'], manifest['producer'], state),
            'time_basis': 'capture_start', 'committed_at': timestamp(manifest.get('created_at'))}


def observe(c, snapshots):
    """One source-generation query per scheduler tick; never enumerate files."""
    row = {'checked_at': time.time(), 'state': 'unknown'}
    try:
        source = snapshots.source()
        row.update(state='ready', source_uuid=source['uuid'], generation=source['generation'])
    except (OSError, RuntimeError, KeyError, ValueError, subprocess.SubprocessError): pass
    save(Path(c['host']) / 'state/native-observation.json', row)


def summary(c, account):
    state = read(c, 'native-cloud.json')
    if c.get('data_storage', {}).get('uuid') and state.get('filesystem') != c['data_storage']['uuid']: state = {}
    local = state.get('accounts', {}).get(account['id'], {})
    stored = local.get('resource_coverage', {})
    backup = account.get('backup') or {}
    result = {'resources': [], 'newer_files': 'unknown', 'checked_at': None}
    for resource in RESOURCES:
        evidence = stored.get(resource, {})
        ident = evidence.get('commit')
        captured = timestamp(evidence.get('captured_at'))
        if resource == 'data' and not ident:
            ident = local.get('data_parent')
            point = state.get('checkpoints', {}).get(ident, {})
            # Only use a checkpoint bound to the successful local cursor.
            captured = timestamp(point.get('created')) if point.get('state') == 'ready' else None
        if not ident: ident = (backup.get('resources', {}).get(resource) or {}).get('commit')
        row = {'resource': resource, 'captured_at': captured, 'committed': bool(ident),
               'pending_at': None}
        pending = local.get(resource + '_pending') or {}
        if pending:
            row['pending_at'] = capture_time(resource, pending.get('id'), pending.get('identity', {}), state)
        result['resources'].append(row)
    # The pending file checkpoint is immutable, even while upload takes hours.
    pending = local.get('data_pending') or {}
    target = state.get('checkpoints', {}).get(pending.get('id') or local.get('data_parent'), {})
    observation = read(c, 'native-observation.json')
    checked = observation.get('checked_at')
    if (type(checked) in (int, float) and 0 <= time.time() - checked <= 90 and
            observation.get('state') == 'ready' and target.get('state') == 'ready' and
            bool(target.get('source_uuid')) and observation.get('source_uuid') == target.get('source_uuid') and
            type(observation.get('generation')) is int and type(target.get('creation_generation')) is int):
        result['newer_files'] = 'yes' if observation['generation'] > target['creation_generation'] else 'not_observed'
        result['checked_at'] = checked
    # No aggregate "up to date": database/config changes need independent evidence.
    return result
