"""Read-only storage admission checks shared by lifecycle and background workers."""
import json,shutil,subprocess
from pathlib import Path
from nas_runtime import user_mode,database_parent
from nas_commands import output

def volume(c):
 if not Path(c['root']).is_dir() or not Path(c['data']).is_dir():raise RuntimeError('NAS SSD/data directory missing')
 from nas_storage import configured,verify
 if configured(c):verify(c)
 elif 'microsoft' in output(['uname','-r']).lower():
  # Stable volume identity, never infer identity from D: existing alone.
  ps=shutil.which('powershell.exe') or '/mnt/c/WINDOWS/System32/WindowsPowerShell/v1.0/powershell.exe'
  parts=Path(c['root']).parts
  drive=c.get('volume_drive',parts[2] if len(parts)>2 and parts[1]=='mnt' else '')
  if len(drive)!=1 or not drive.isascii() or not drive.isalpha() or parts[:3]!=('/', 'mnt', drive.lower()):raise RuntimeError('Unsupported Windows NAS root/drive')
  code="[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-Volume -DriveLetter '"+drive+"' | Select-Object UniqueId,FileSystem | ConvertTo-Json -Compress"
  v=json.loads(output([ps,'-NoProfile','-NonInteractive','-Command',code]))
  if c['volume_guid'].lower()!=v['UniqueId'].split('{')[-1].split('}')[0].lower() or v['FileSystem']!='NTFS':raise RuntimeError('Wrong NAS volume identity/filesystem')
 else:
  expected=c.get('linux_volume_uuid')
  if not expected:raise RuntimeError('Linux volume identity adapter not configured')
  if output(['findmnt','-n','-o','UUID','--target',c['root']])!=expected:raise RuntimeError('Linux volume UUID mismatch')
 if shutil.disk_usage(c['data']).free<c['critical_outer_free']:raise RuntimeError('Outer disk free space below critical threshold')
 if shutil.disk_usage(database_parent(c)).free<c.get('critical_image_outer_free',c['critical_outer_free']):raise RuntimeError('Database backing disk free space below critical threshold')
 if user_mode(c) and shutil.disk_usage(c['host']).free<c.get('critical_system_free',c['critical_outer_free']):raise RuntimeError('System runtime disk free space below critical threshold')
 from nas_capacity import check as check_capacity
 check_capacity(c)

def mounted(c):
 if user_mode(c):
  try:verify_mount(c);return True
  except (RuntimeError,OSError,subprocess.SubprocessError):return False
 p=Path(c['mount'])
 return p.is_dir() and subprocess.run(['mountpoint','-q',str(p)]).returncode==0

def verify_mount(c):
 from nas_database_storage import verify
 return verify(c)
