#!/usr/bin/env python3
"""Explicit root fixture: format ONLY a new 256 MiB regular file under /run.

No production config, physical device formatting, cloud access or app changes.
Normal unmount only; preserve fixture on cleanup failure.
"""
import sys
sys.dont_write_bytecode = True
import importlib.util
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
spec = importlib.util.spec_from_file_location('helper', Path(__file__).resolve().parents[1] / 'privileged/btrfs-helper.py')
helper = importlib.util.module_from_spec(spec); spec.loader.exec_module(helper)


def run(args, **kw):
    return subprocess.check_output(args, text=True, **kw).strip()


def main():
    if os.geteuid() != 0: raise RuntimeError('This bounded filesystem fixture requires root')
    root = Path(tempfile.mkdtemp(prefix='garden-btrfs-helper-', dir='/run'))
    image = root / 'fixture.img'; mount = root / 'fs'; mount.mkdir()
    loop = None; mounted = False
    try:
        fd = os.open(image, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.truncate(256 * 1024**2)
            run(['mkfs.btrfs', '-q', '/proc/self/fd/' + str(stream.fileno())], pass_fds=(stream.fileno(),))
        loop = run(['losetup', '--find', '--show', str(image)])
        run(['mount', '-t', 'btrfs', loop, str(mount)]); mounted = True
        source = mount / 'data'; work = mount / 'checkpoints'
        run(['btrfs', 'subvolume', 'create', str(source)])
        work.mkdir(mode=0o700)
        (source / 'fixture.txt').write_text('first version\n')
        # A migration keeps a CoW rollback copy outside the helper workspace.
        # Its shared extents must belong to the same accounting group, without
        # granting the helper permission to open/delete that retained subvolume.
        retained = mount / 'retained-original'
        run(['btrfs', 'subvolume', 'snapshot', '-r', str(source), str(retained)])
        run(['btrfs', 'quota', 'enable', str(mount)])
        run(['btrfs', 'quota', 'rescan', '-w', str(mount)])
        info = run(['btrfs', 'subvolume', 'show', str(source)])
        fields = {line.split(':', 1)[0].strip(): line.split(':', 1)[1].strip() for line in info.splitlines() if ':' in line}
        group = '1/12345'; active = '0/' + fields['Subvolume ID']
        run(['btrfs', 'qgroup', 'create', group, str(mount)])
        run(['btrfs', 'qgroup', 'assign', active, group, str(mount)])
        retained_info = run(['btrfs', 'subvolume', 'show', str(retained)])
        retained_fields = {line.split(':', 1)[0].strip(): line.split(':', 1)[1].strip() for line in retained_info.splitlines() if ':' in line}
        run(['btrfs', 'qgroup', 'assign', '0/'+retained_fields['Subvolume ID'], group, str(mount)])
        run(['btrfs', 'quota', 'rescan', '-W', str(mount)])
        with helper.directory(source) as sourcefd, helper.directory(work) as workfd:
            row = {'source_uuid': fields['UUID'], 'filesystem_uuid': helper.filesystem_uuid(sourcefd),
                   'work_inode': work.stat().st_ino, 'qgroup': group, 'active_group': active,
                   'old_block_budget': 64 * 1024**2, 'minimum_free': 32 * 1024**2}
            cap = helper.Capability(row, sourcefd, workfd)
            assert cap.operation('resources')['io_devices'] == [loop]
            first = '1' * 32; second = '2' * 32
            a = cap.operation('create', first)
            assert cap.operation('exists', first) == {'exists': True}
            (source / 'fixture.txt').write_text('second version\n')
            b = cap.operation('create', second)
            assert a['snapshot_uuid'] != b['snapshot_uuid']
            # Keep a cancellation writer open, redirect only this test's stream output.
            cancel_read, cancel_write = os.pipe(); saved_in = os.dup(0); saved_out = os.dup(1)
            try:
                os.dup2(cancel_read, 0)
                for ident, parent, name in ((first, None, 'base.stream'), (second, first, 'delta.stream')):
                    with (root / name).open('wb') as output:
                        os.dup2(output.fileno(), 1)
                        cap.operation('send', ident, parent=parent,
                                      expected_uuid=a['snapshot_uuid'] if ident==first else b['snapshot_uuid'],
                                      parent_uuid=a['snapshot_uuid'] if parent else None)
                    assert (root / name).stat().st_size > 0
            finally:
                os.dup2(saved_in, 0); os.dup2(saved_out, 1)
                for fd in (cancel_read, cancel_write, saved_in, saved_out): os.close(fd)
            restored = mount / 'restore'; restored.mkdir()
            for name in ('base.stream', 'delta.stream'):
                with (root / name).open('rb') as stream:
                    subprocess.run(['btrfs', 'receive', str(restored)], stdin=stream, stdout=subprocess.DEVNULL, check=True)
            assert (restored / ('s-' + second) / 'fixture.txt').read_text() == 'second version\n'
            try: cap.operation('delete', first, expected_uuid=b['snapshot_uuid'])
            except RuntimeError: pass
            else: raise AssertionError('Wrong-UUID deletion accepted')
            cap.operation('delete', first, expected_uuid=a['snapshot_uuid'])
            assert cap.operation('exists', first) == {'exists': False}
            assert (source / 'fixture.txt').read_text() == 'second version\n'
        print('PASS: real Btrfs identity, accounting, snapshots, base/incremental stream, receive and guarded deletion')
    finally:
        if mounted:
            subprocess.run(['umount', str(mount)], check=True)
        if loop: subprocess.run(['losetup', '-d', loop], check=True)
        shutil.rmtree(root)


if __name__ == '__main__': main()
