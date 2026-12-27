"""Declarative application and built-in capabilities. No runtime dependencies."""
APPS = {'immich': {'database_prepare': 'immich',
            'database_environment': {'file': 'immich.env', 'password_key': 'DB_PASSWORD'},
            'caches': {'machine_learning': {'default': 'cache/ml',
                                            'service': 'immich-machine-learning',
                                            'target': '/cache',
                                            'environment': 'NAS_ML_CACHE'}},
            'intelligence': {'adapter': 'immich',
                             'cache': 'machine_learning',
                             'feature': 'intelligence',
                             'service': 'immich-server',
                             'ml_service': 'immich-machine-learning',
                             'endpoint': 'immich',
                             'database': 'immich',
                             'owner_binding': 'immich_user_id'},
            'upgrade': {'images': {'IMMICH_SERVER_IMAGE': {'repository': 'ghcr.io/immich-app/immich-server',
                                                           'service': 'immich-server',
                                                           'prefix': 'v'},
                                   'IMMICH_ML_IMAGE': {'repository': 'ghcr.io/immich-app/immich-machine-learning',
                                                       'service': 'immich-machine-learning',
                                                       'prefix': 'v'}},
                        'discovery': {'adapter': 'github-release',
                                      'url': 'https://api.github.com/repos/immich-app/immich/releases/latest'},
                        'release_url': 'https://github.com/immich-app/immich/releases'},
            'accounts': {'adapter': 'immich_oidc',
                         'service': 'immich-server',
                         'identity_service': 'authentik-server',
                         'endpoint': 'immich',
                         'database': 'immich',
                         'provider': 'immich',
                         'owner_binding': 'immich_user_id'},
            'backup_state_paths': ['state/app-intelligence/immich-generations.json',
                                   'state/app-intelligence/immich.json',
                                   'state/app-accounts/immich.json',
                                   'state/app-accounts/provider-immich.json'],
            'public_origin_key': 'immich',
            'backup_primary_database': True,
            'backup_ignore_changes': ['immich/backups/.immich',
                                      'immich/encoded-video/.immich',
                                      'immich/library/.immich',
                                      'immich/profile/.immich',
                                      'immich/thumbs/.immich',
                                      'immich/upload/.immich'],
            'log_order': ['immich-server', 'immich-machine-learning', 'database', 'cache'],
            'backup_writer_services': ['immich-server'],
            'data_paths': ['immich'],
            'database': 'immich',
            'database_user': 'immich',
            'name': 'Immich 相册',
            'icon': 'photo',
            'modules': ['immich', 'ml'],
            'primary': ['immich'],
            'description': '备份照片与视频，管理原件、缩略图与转码；可选智能检索和人脸识别。',
            'purpose': '管理照片原件、上传、缩略图和转码；智能检索与人脸识别是相册的可选功能。',
            'lifecycle': '关闭相册会同时停止它的所有功能。重新开启时恢复保存的功能设置。',
            'features': [{'id': 'intelligence',
                          'name': '智能检索与人脸识别',
                          'description': '按内容搜索照片，识别人脸；仅在相册运行时生效。',
                          'module': 'ml',
                          'preference': 'ml_preference',
                          'requires_parent': True}]},
 'shared': {'upgrade': {'images': {'SYNCTHING_IMAGE': {'repository': 'syncthing/syncthing',
                                                       'service': 'syncthing'}},
                        'discovery': {'adapter': 'docker-tags',
                                      'url': 'https://hub.docker.com/v2/repositories/syncthing/syncthing/tags?page_size=100'},
                        'release_url': 'https://github.com/syncthing/syncthing/releases'},
            'details_adapter': 'full_sync',
            'data_owner': {'uid': 1000, 'gid': 1000},
            'backup_state_paths': ['state/syncthing/config.xml',
                                   'state/syncthing/cert.pem',
                                   'state/syncthing/key.pem',
                                   'state/syncthing/https-cert.pem',
                                   'state/syncthing/https-key.pem'],
            'data_paths': ['shared'],
            'name': '共享同步盘',
            'icon': 'sync',
            'modules': ['syncthing'],
            'primary': ['syncthing'],
            'description': '同步设备与 NAS 的共享文件；离线可读写，保留冲突副本和历史版本。',
            'purpose': '在设备与 NAS 的共享空间之间同步文件。冲突保留双方副本，NAS 保留历史版本。',
            'lifecycle': '应用开关控制整个同步服务；暂停共享只暂停文件同步，绑定关系和本地文件保留。'},
 'joplin': {'database_environment': {'file': 'joplin.env',
                                     'password_key': 'POSTGRES_PASSWORD',
                                     'origin_key': 'knowledge',
                                     'origin_environment': 'APP_BASE_URL'},
            'upgrade': {'images': {'JOPLIN_IMAGE': {'repository': 'joplin/server', 'service': 'joplin'}},
                        'discovery': {'adapter': 'docker-tags',
                                      'url': 'https://hub.docker.com/v2/repositories/joplin/server/tags?page_size=100'},
                        'release_url': 'https://joplinapp.org/help/about/changelog/server/'},
            'sso_login_path': 'login/sso-saml',
            'client_instructions': '在 Joplin 客户端选择 Joplin Server，同步笔记与附件；网页入口用于账户管理。',
            'details_adapter': 'client_sync',
            'data_owner': {'uid': 1001, 'gid': 1001},
            'public_origin_key': 'knowledge',
            'backup_state_paths': ['state/joplin-account.json'],
            'data_paths': ['joplin'],
            'database': 'joplin',
            'database_user': 'joplin',
            'name': 'Joplin 笔记',
            'icon': 'book',
            'modules': ['knowledge'],
            'primary': ['knowledge'],
            'description': '用手机和电脑离线写笔记、日记与长文，联网后同步标签、图片和附件。',
            'purpose': 'Joplin 客户端负责写作；此服务提供私人同步与账户管理。',
            'lifecycle': '关闭后客户端仍可离线编辑；恢复服务后打开客户端同步。手机后台或锁屏时同步可能中断。'},
 'git': {'user_data_owner': {'uid': 1000, 'gid': 1000},
         'details_adapter': 'git_ssh',
         'git_ssh': {'service': 'git'},
         'data_owner': {'uid': 1000, 'gid': 1000},
         'backup_state_paths': ['state/git'],
         'data_paths': ['git'],
         'name': 'Git 仓库',
         'icon': 'git',
         'modules': ['git'],
         'primary': ['git'],
         'description': '通过授权 SSH 公钥推送、拉取 Git 仓库，保存项目版本。',
         'purpose': '使用授权 SSH 公钥推送、拉取 Git 裸仓库；不提供交互式 shell。',
         'lifecycle': '关闭后暂停推送和拉取，保留仓库。'},
 'platform': {'user_state_owners': [{'path': 'state/authentik', 'uid': 1000, 'gid': 1000}],
              'public_origin_key': 'meta',
              'backup_state_paths': ['state/authentik',
                                     'state/cloud-gateway/config.json',
                                     'state/desired-modules.json',
                                     'state/autostart.json',
                                     'state/disabled.json',
                                     'state/schedules.json',
                                     'state/remote.json',
                                     'state/shared-postgres.json',
                                     'state/sso-accounts.json',
                                     'state/identity-certificate.json',
                                     'state/cloud-accounts.json',
                                     'state/cloud-removed-accounts.json',
                                     'state/backup-settings.json',
                                     'state/native-postgres.json',
                                     'state/native-postgres-history'],
              'backup_sqlite_paths': ['state/cloud-gateway/data.db'],
              'database_activation_config': 'authentik.env',
              'backup_writer_modules': ['identity'],
              'database': 'platform_auth',
              'database_user': 'platform_auth',
              'name': '零号庭院基础服务',
              'icon': 'server',
              'modules': ['meta', 'postgres', 'identity', 'cloud'],
              'primary': ['meta', 'postgres', 'identity'],
              'description': '提供管理、私人远程访问与共享 PostgreSQL；各应用使用独立账户和数据库。',
              'purpose': '提供管理、认证和安全的私人访问入口；管理容器只读挂载 data。',
              'lifecycle': '由主机维护，避免关闭管理或远程连接导致失联。',
              'protected': True}}
# Recovery payloads retain these fields. Content comparison ignores only the
# observations declared by the owning resource; new/unknown fields still count.
APPS['platform']['backup_observations'] = {
 'state/cloud-accounts.json': {'accounts.*': [
  'backup','backup_job','verification','verified_at','next_verify_after',
  'diagnosis_required','health','error','state',
 ]},
}
BUILTINS = {'smb': {'name': 'SMB 网络共享',
         'owner': 'platform',
         'module': 'smb',
         'services': ['smb'],
         'data_paths': ['.'],
         'data_read_only': True,
         'share': 'nas',
         'port': 'smb'}}
for capability in BUILTINS.values():
 APPS[capability['owner']]['modules'].append(capability['module'])


MODULES = {'cloud': ['cloud-gateway'],
 'identity': ['authentik-server', 'authentik-worker'],
 'immich': ['immich-server', 'cache'],
 'postgres': ['database'],
 'ml': ['immich-machine-learning'],
 'meta': ['meta'],
 'knowledge': ['joplin'],
 'git': ['git'],
 'smb': ['smb'],
 'syncthing': ['syncthing']}
BUSINESS=[module for app in APPS.values() if not app.get("protected") for module in app["modules"]]+[item["module"] for item in BUILTINS.values()]

# Module policy is declared once beside application capabilities. Service names
# remain deployment identifiers; generic planning never dispatches on app IDs.
MODULE_POLICY = {'meta': {'required': True,
          'controller': True,
          'shutdown_order': 40,
          'readiness': 'management',
          'sso_client': True},
 'postgres': {'required': True, 'database_provider': True, 'shutdown_order': 30, 'clean_exit': True},
 'identity': {'identity_provider': True,
              'prepared_path': ('sso', 'prepared'),
              'database': True,
              'credentials': 'authentik.env',
              'shutdown_order': 10},
 'cloud': {'prepared_path': ('cloud_bridge_prepared',), 'shutdown_order': 10},
 'immich': {'database': True, 'sso_client': True, 'shutdown_order': 10},
 'ml': {'database': True,
        'enabled_path': ('ml_enabled',),
        'parent': 'immich',
        'preference': 'ml_preference',
        'minimum_memory': 5368709120,
        'shutdown_order': 10},
 'knowledge': {'database': True, 'sso_client': True, 'ready_adapter': 'joplin', 'shutdown_order': 10},
 'git': {'shutdown_order': 10},
 'smb': {'shutdown_order': 10},
 'syncthing': {'shutdown_order': 10}}
SERVICE_POLICY = {'cache': {'shutdown_order': 20}}


def value(c, path):
 for key in path:
  if not isinstance(c,dict):return None
  c=c.get(key)
 return c


def available(c, module):
 spec=MODULE_POLICY.get(module,{})
 return all(bool(value(c,spec[key])) for key in ('prepared_path','enabled_path') if key in spec)


def required_modules(c):
 return [m for m in MODULES if MODULE_POLICY.get(m,{}).get('required') or
         ('prepared_path' in MODULE_POLICY.get(m,{}) and available(c,m))]


def dependents(module, ancestry=()):
 if module in ancestry:raise RuntimeError('Cyclic module dependency')
 result=[module]
 for item,spec in MODULE_POLICY.items():
  if spec.get('parent')==module:result.extend(dependents(item,(*ancestry,module)))
 return result


def service_policy(service):
 owner=next((spec for m,spec in MODULE_POLICY.items() if service in MODULES.get(m,[])),{})
 return {**owner,**SERVICE_POLICY.get(service,{})}

def backup_services(modules):
 """Derive write participants from registration, never from application IDs."""
 result=[]
 for app in APPS.values():
  writes=(bool(app.get('data_paths')) and not app.get('data_read_only',False)) or bool(app.get('database'))
  if not writes:continue
  services=app.get('backup_writer_services')
  if services is None:services=[service for module in app.get('backup_writer_modules',app['modules']) for service in modules[module]]
  for service in services:
   if service not in result:result.append(service)
 return result


def validate():
 """Reject ambiguous registrations before any lifecycle or provisioning mutation."""
 import re
 if set(MODULE_POLICY)!=set(MODULES):raise RuntimeError('Module policy and service registry differ')
 owners={};services={}
 for module,items in MODULES.items():
  if not items or len(items)!=len(set(items)):raise RuntimeError('Empty or duplicated module services')
  for service in items:
   if service in services:raise RuntimeError('Service belongs to multiple modules: '+service)
   services[service]=module
  parent=MODULE_POLICY[module].get('parent')
  if parent and parent not in MODULES:raise RuntimeError('Unknown module parent')
  dependents(module)
 for app,spec in APPS.items():
  for module in spec['modules']:
   if module not in MODULES or module in owners:raise RuntimeError('Unknown or multiply owned module: '+module)
   owners[module]=app
  if not set(spec['primary'])<=set(spec['modules']):raise RuntimeError('Primary module is outside application ownership')
  for key in ('database','database_user'):
   if spec.get(key) and not re.fullmatch(r'[a-z][a-z0-9_]{0,62}',spec[key]):raise RuntimeError('Invalid registered database identifier')
  environment=spec.get('database_environment')
  if environment:
   if not re.fullmatch(r'[a-z0-9_-]+\.env',environment['file']):raise RuntimeError('Invalid database environment filename')
   for key in ('password_key','origin_environment'):
    if environment.get(key) and not re.fullmatch(r'[A-Z][A-Z0-9_]*',environment[key]):raise RuntimeError('Invalid database environment key')
 if set(owners)!=set(MODULES):raise RuntimeError('Unowned module in service registry')
