"""Maintenance admission and bounded backup handoff.

Lock order: maintenance gate -> account lock (briefly) -> lifecycle lock.
Backup launch holds the account lock, then tries shared admission WITHOUT
waiting. Thus it cannot deadlock a maintenance request waiting for that account.
The gate is a kernel flock: process exit releases intent without stale flags.
"""
from contextlib import contextmanager
from pathlib import Path
import time
from nas_locks import file_lock, BusyError
from nas_backup_control import status, cancel


def gate(c):
    return Path(c['host']) / 'state/maintenance.lock'


@contextmanager
def backup_admission(c):
    with file_lock(gate(c), shared=True,
                   message='应用升级正在等待或执行互斥维护，网盘备份稍后继续'):
        yield


def quiesce_cloud(c, *, timeout):
    # No lifecycle lock here. Cancellation must reach a worker holding SH.
    with file_lock(Path(c['host']) / 'state/cloud-account.lock', timeout=timeout,
                   message='等待网盘账号操作超时，尚未切换应用版本'):
        job = status(c)['operation']
        if job.get('kind') == 'cloud' and job.get('state') in ('running', 'cancelling'):
            try:
                cancel(c, job['id'])
            except RuntimeError:
                current = status(c)['operation']
                if current.get('id') == job['id'] and current.get('state') in ('running', 'cancelling'):
                    raise


@contextmanager
def maintenance(c, lifecycle, *, timeout=180):
    deadline = time.monotonic() + timeout
    def remaining():
        value = deadline - time.monotonic()
        if value <= 0:
            raise BusyError('等待互斥维护超时，尚未切换应用版本')
        return value
    with file_lock(gate(c), timeout=remaining()):
        quiesce_cloud(c, timeout=remaining())
        # The account lock is released before waiting: the backup worker needs
        # it to publish its cancellation/final state and release lifecycle SH.
        with lifecycle(timeout=remaining()):
            yield
