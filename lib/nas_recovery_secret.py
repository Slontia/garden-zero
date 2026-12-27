"""Read existing recovery credentials; no transport or scheduling policy."""
from pathlib import Path
from nas_stream import IntegrityError
def password(c):
 p=Path(c['host'])/'secrets/backup-password'
 if p.is_symlink():raise IntegrityError('Linked recovery password refused')
 value=p.read_bytes().strip()
 if len(value)<32:raise IntegrityError('Native backup requires the existing strong recovery password')
 return value
