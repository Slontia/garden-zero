"""Engine selection without importing optional native backup dependencies."""
ENGINE='btrfs-v1'

def enabled(c):
 engine=c.get('cloud_backup_engine','restic-online')
 if engine not in ('disabled','restic-online',ENGINE):raise RuntimeError('Unsupported configured cloud backup engine')
 return engine==ENGINE


def availability(c):
 engine = c.get('cloud_backup_engine', 'restic-online')
 enabled(c)  # Reject unknown settings rather than silently falling back.
 if engine == 'disabled':
  return {'available': False, 'reason': '当前实例未启用网盘备份；Btrfs 增量备份需要 Btrfs 存储，基础应用不受影响。'}
 if engine == ENGINE and c.get('data_storage', {}).get('driver') not in ('btrfs', 'btrfs-path'):
  return {'available': False, 'reason': '当前数据存储不支持 Btrfs 增量备份，基础应用不受影响。'}
 return {'available': True, 'reason': 'Btrfs 网盘备份还需注册受限备份权限。' if engine == ENGINE else '使用显式配置的兼容备份引擎。'}


def require_cloud(c):
 capability = availability(c)
 if not capability['available']: raise RuntimeError(capability['reason'])
