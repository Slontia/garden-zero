"""Explicit package-manager capabilities; independent of NAS applications."""
from pathlib import Path


def profile(rows=None):
    if rows is None:
        rows = dict(line.split('=', 1) for line in Path('/etc/os-release').read_text().splitlines() if '=' in line)
    rows = {key: value.strip('"') for key, value in rows.items()}
    system, version = rows.get('ID'), rows.get('VERSION_ID')
    if system == 'ubuntu' and version in ('22.04', '24.04', '26.04'):
        return {'id': system, 'version': version, 'manager': 'apt',
                'dependencies': ['git', 'python3', 'python3-yaml', 'curl', 'ca-certificates', 'uidmap',
                                 'dbus-user-session', 'slirp4netns', 'fuse-overlayfs', 'util-linux']}
    if system == 'centos' and version in ('9', '10') and 'Stream' in rows.get('NAME', ''):
        return {'id': system, 'version': version, 'manager': 'dnf',
                'dependencies': ['git', 'python3', 'python3-pyyaml', 'curl', 'ca-certificates',
                                 'shadow-utils', 'shadow-utils-subid', 'dbus-daemon', 'slirp4netns',
                                 'fuse-overlayfs', 'util-linux', 'dnf-plugins-core', 'gnupg2']}
    raise RuntimeError('Automatic host installation has no adapter for this distribution; prepare dependencies manually and use garden setup')


def packages(host, filesystem):
    result = list(host['dependencies'])
    if filesystem == 'btrfs': result.extend(['btrfs-progs', 'python3-cryptography', 'python3-psycopg2'])
    return result
