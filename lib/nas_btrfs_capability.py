"""Unprivileged client for the separately registered Btrfs capability."""
import json
import subprocess
from pathlib import Path
from nas_btrfs_stream import ProcessStream
from nas_runtime import identity
from nas_stream import identifier, IntegrityError

HELPER = '/usr/local/libexec/garden-zero-btrfs'


class Checkpoint:
    def __init__(self, snapshots, ident): self.snapshots, self.ident = snapshots, identifier(ident)
    def exists(self): return self.snapshots.request('exists', self.ident)['exists']


class Snapshots:
    def __init__(self, c):
        from nas_storage import verify
        self.c, self.verify = c, verify
        verify(c)
        from nas_namespace import verify as verify_namespace
        self.namespace = verify_namespace(c)
        self.instance, _ = identity(c)
        self.mount = Path(c['data_storage']['mount'])
        self.root = Path(c['data_storage']['state'])
        if self.root.is_symlink() or not self.root.is_dir():
            raise IntegrityError('Checkpoint metadata directory missing or linked')

    def command(self, action, ident=None, parent=None, expected_uuid=None, parent_uuid=None):
        args = ['/usr/bin/sudo', '-n', '--', HELPER, self.instance, action]
        if ident is not None: args += ['--checkpoint', identifier(ident)]
        if parent is not None: args += ['--parent', identifier(parent)]
        if expected_uuid is not None: args += ['--expected-uuid', expected_uuid]
        if parent_uuid is not None: args += ['--parent-uuid', parent_uuid]
        return args

    def request(self, action, ident=None, **kw):
        self.verify(self.c)
        result = subprocess.run(self.command(action, ident, **kw), capture_output=True, text=True, timeout=130)
        if result.returncode:
            raise RuntimeError('Btrfs capability unavailable: ' + result.stderr.strip()[:1000])
        return json.loads(result.stdout)

    def source(self): return self.request('source')
    def path(self, ident): return Checkpoint(self, ident)
    def metadata(self, ident):
        return {**self.request('info', ident), 'posix_namespace': self.namespace}
    def create(self, ident, *, qgroup=None):
        # Group is administrator-registered; caller cannot choose another tenant's group.
        return {**self.request('create', ident), 'posix_namespace': self.namespace}
    def discard(self, ident, expected_uuid): return self.request('delete', ident, expected_uuid=expected_uuid)
    def send(self, ident, parent=None, *, check=lambda:None):
        metadata = self.metadata(ident)
        if parent: metadata['parent_uuid'] = self.metadata(parent)['snapshot_uuid']
        return ProcessStream(self.command('send', ident, parent, metadata['snapshot_uuid'], metadata.get('parent_uuid')), check=check, cooperative=True), metadata


class Budget:
    def __init__(self, snapshots, **kwargs):
        self.snapshots = snapshots
        self.group = snapshots.request('limits')['qgroup']
        self.old_blocks = kwargs.get('old_blocks')
        self.minimum_free = kwargs.get('minimum_free')
    def prepare(self): self.check()  # Provisioning belongs to explicit host preparation.
    def check(self):
        from nas_snapshot_budget import BudgetExceeded
        try: value = self.snapshots.request('budget')
        except RuntimeError as error:
            if 'space budget exceeded' in str(error): raise BudgetExceeded(str(error)) from error
            raise
        if self.old_blocks is not None and value['old_bytes'] > self.old_blocks:
            raise BudgetExceeded('Instance checkpoint budget exceeded')
        if self.minimum_free is not None and value['free'] < self.minimum_free:
            raise BudgetExceeded('Instance checkpoint safety reserve needed')
        self.group = value['qgroup']
        return value
