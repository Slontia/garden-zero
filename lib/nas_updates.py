"""Explicit application upgrades, immutable plans and per-instance image overrides."""
import contextlib, datetime, errno, fcntl, hashlib, json, logging, os, re, shutil, socket, ssl, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, uuid
from pathlib import Path
from nas_mirror import atomic
from nas_runtime import docker
from nas_upgrade_backup import assess as assess_backup

ACTIVE = ('checking', 'applying')

def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def read(path, default=None):
    if path.is_symlink(): raise RuntimeError('Linked upgrade metadata refused')
    return json.loads(path.read_text()) if path.exists() else default

def capability(app):
    from nas_registry import APPS
    if not isinstance(app, str) or app not in APPS or not APPS[app].get('upgrade'):
        raise RuntimeError('此应用不支持自动升级')
    return APPS[app]['upgrade']

def directory(c):
    path=Path(c['host'])/'state/app-updates'
    if path.is_symlink(): raise RuntimeError('Linked upgrade directory refused')
    path.mkdir(mode=0o700,exist_ok=True)
    return path

@contextlib.contextmanager
def guard(c,app):
    capability(app)
    with (directory(c)/(app+'.lock')).open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        yield

def state(c,app):
    capability(app)
    row=read(directory(c)/(app+'.json'),{})
    if row.get('state') in ACTIVE:
        from nas_backup_control import alive
        if not alive(row):
            row={**row,'state':'interrupted','error':'升级进程已退出；若已开始切换，请维护者检查数据库和镜像，不要直接降级。'}
    return row

def save(c,app,row): atomic(directory(c)/(app+'.json'),row)
def version(value):
    if not isinstance(value,str) or not re.fullmatch(r'v?\d+\.\d+\.\d+',value):
        raise RuntimeError('仅支持明确的稳定版本号，例如 3.4.2；不支持 latest 或预发布版本')
    return tuple(map(int,value.lstrip('v').split('.')))

def overrides(c):
    result=read(Path(c['host'])/'config/image-overrides.json',{})
    from nas_registry import APPS
    allowed={key:item['repository'] for app in APPS.values() for key,item in app.get('upgrade',{}).get('images',{}).items()}
    if not isinstance(result,dict): raise RuntimeError('Invalid image overrides')
    for key,row in result.items():
        repo=allowed.get(key)
        if not repo or not isinstance(row,dict): raise RuntimeError('Unregistered upgrade image')
        ref=row.get('image','');ident=row.get('id','')
        if not re.fullmatch(re.escape(repo)+r'@sha256:[a-f0-9]{64}',ref) or ident!=ref.split('@')[1]:
            raise RuntimeError('Invalid pinned upgrade image')
        if not row.get('source','').startswith(repo+':'):raise RuntimeError('Invalid upgrade source')
        version(row['source'].split(':')[-1])
    return result

def effective_locks(c):
    base=read(Path(c['root'])/'templates/versions.lock.json')
    return {**base,**overrides(c)}

def current(c,app):
    spec=capability(app);versions=read(Path(c['host'])/'config/versions.json',{})
    if any(key not in versions for key in spec['images']):raise RuntimeError('请先完成实例部署')
    return {key:versions[key] for key in spec['images']}

def fingerprint(rows):return hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()

class VersionLookupError(RuntimeError):
    def __init__(self,message,diagnostic):
        super().__init__(message)
        self.diagnostic=diagnostic


def lookup_proxies(c):
    # A systemd worker need not inherit the interactive shell's environment.
    # Saved per-instance choices take precedence, including an explicit empty value.
    proxies=urllib.request.getproxies()
    path=Path(c['host'])/'config/compose.env'
    if path.is_symlink():raise RuntimeError('Linked proxy configuration refused')
    if path.exists():
        for line in path.read_text().splitlines():
            key,separator,value=line.partition('=')
            if separator and key in ('NAS_HTTP_PROXY','NAS_HTTPS_PROXY'):
                scheme=key[4:-6].lower()
                if value:proxies[scheme]=value
                else:proxies.pop(scheme,None)
    return proxies


def lookup_error(url,error,proxied):
    reason=getattr(error,'reason',error)
    info={'host':urllib.parse.urlsplit(url).hostname,'exception':type(error).__name__,
          'reason_type':type(reason).__name__,'via_proxy':proxied}
    code=getattr(reason,'errno',None)
    if isinstance(code,int):info['errno']=code
    if isinstance(error,urllib.error.HTTPError):
        info.update(category='http',http_status=error.code)
        message='上游返回 HTTP '+str(error.code)+'，请检查访问限制或代理配置'
    elif isinstance(reason,ssl.SSLCertVerificationError):
        info['category']='certificate';message='证书校验失败，请检查系统时间和证书链'
    elif isinstance(reason,ssl.SSLError):
        info['category']='tls';message='TLS 连接失败，请检查网络或代理配置'
    elif isinstance(reason,socket.gaierror):
        info['category']='dns';message='域名解析失败，请检查宿主 DNS 或代理配置'
    elif isinstance(reason,TimeoutError) or code==errno.ETIMEDOUT:
        info['category']='timeout';message='连接超时，请检查宿主网络或实例代理配置'
    elif code in (errno.ENETUNREACH,errno.EHOSTUNREACH):
        info['category']='unreachable';message='网络不可达，请检查宿主网络或实例代理配置'
    elif code==errno.ECONNREFUSED:
        info['category']='refused';message='连接被拒绝，请检查代理或上游服务'
    else:
        info['category']='network';message='网络请求失败，请检查宿主网络或实例代理配置'
    # Never serialize exception text, URLs with queries, or proxy credentials.
    return VersionLookupError('无法获取版本信息：'+message,info)


def fetch(c,url):
    proxies=lookup_proxies(c)
    req=urllib.request.Request(url,headers={'User-Agent':'Garden-Zero-Updater','Accept':'application/json'})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
    try:
        with opener.open(req,timeout=25) as response:
            payload=response.read(2*1024*1024+1)
            if len(payload)>2*1024*1024:raise RuntimeError('Version response too large')
    except (urllib.error.URLError,OSError) as error:
        endpoint=urllib.parse.urlsplit(url)
        failure=lookup_error(url,error,bool(proxies.get(endpoint.scheme)) and not urllib.request.proxy_bypass(endpoint.hostname))
        if isinstance(error,urllib.error.HTTPError):error.close()
        raise failure from None
    return json.loads(payload)

def candidate(c,spec,target):
    if target:version(target);return target
    discovery=spec['discovery']
    rows=fetch(c,discovery['url'])
    if discovery['adapter']=='github-release':
        if rows.get('draft') or rows.get('prerelease'):raise RuntimeError('上游未提供稳定版本')
        value=rows['tag_name'];version(value);return value
    if discovery['adapter']=='docker-tags':
        values=[x['name'] for x in rows.get('results',[]) if re.fullmatch(r'v?\d+\.\d+\.\d+',x.get('name',''))]
        if not values:raise RuntimeError('未找到稳定版本，请手动填写目标版本')
        return max(values,key=version)
    raise RuntimeError('Unknown version discovery adapter')

def command(c,args,timeout=900):
    result=subprocess.run(docker(c)+args,capture_output=True,text=True,timeout=timeout)
    if result.returncode:
        from nas_log_redaction import clean_log
        detail=clean_log(result.stderr or result.stdout)
        detail=re.sub(r'https?://[^\s\"<>]+','[URL 已隐藏]',detail)
        raise RuntimeError('Docker 操作失败：'+detail[-1800:])
    return result.stdout

def prepare(c,app,target):
    spec=capability(app);before=current(c,app);target=candidate(c,spec,target);number=version(target)
    old=[version(row['source'].rsplit(':',1)[-1]) for row in before.values()]
    if any(number[0]!=item[0] for item in old):raise RuntimeError('跨主版本升级需要单独迁移评估，本入口不自动执行')
    if any(number<=item for item in old):raise RuntimeError('目标版本必须高于当前版本；不支持降级或重复升级')
    from nas_capacity import check as capacity_check
    capacity_check(c)
    if shutil.disk_usage(Path(c['host'])).free<2*1024**3:raise RuntimeError('运行盘至少需要 2 GiB 空闲空间用于升级准备')
    images={}
    for key,item in spec['images'].items():
        ref=item['repository']+':'+item.get('prefix','')+'.'.join(map(str,number))
        capacity_check(c)
        command(c,['pull',ref])
        info=json.loads(command(c,['image','inspect',ref],30))[0]
        if info['Architecture']!=before[key]['architecture']:raise RuntimeError('目标镜像架构与当前实例不匹配')
        refs=[r for r in info.get('RepoDigests',[]) if r.startswith(item['repository']+'@sha256:')]
        if len(refs)!=1:raise RuntimeError('无法唯一确定目标镜像摘要')
        images[key]={'source':ref,'image':refs[0],'id':refs[0].split('@')[1],'architecture':info['Architecture']}
    return {'target':'.'.join(map(str,number)),'before':before,'fingerprint':fingerprint(before),'images':images,'release_url':spec['release_url']}

from nas_upgrade_guard import blocked_services

from nas_upgrade_guard import ensure_start

def replace_text(path,text):
    if path.is_symlink():raise RuntimeError('Linked deployment file refused')
    temp=path.with_name(path.name+'.upgrade-tmp')
    fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'w') as stream:stream.write(text);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
        from nas_mirror import sync_directory
        sync_directory(path.parent)
    finally:temp.unlink(missing_ok=True)

def apply(c,app,row):
    from nas_operations import lock
    from nas_volume import volume,verify_mount
    from nas_commands import inventory,wait_services
    from nas_runtime import verify_daemon
    spec=capability(app);plan=row['plan'];root=Path(c['host'])
    row['phase']='等待备份安全结束及维护锁';save(c,app,row)
    from nas_maintenance import maintenance
    with maintenance(c,lambda **options:lock(c=c,**options)):
        if blocked_services(c):raise RuntimeError('另有未完成的应用升级，请先处理')
        if (root/'state/deployment-blocked').exists():raise RuntimeError('存储保护开启，不能升级')
        verify_daemon(c);volume(c);verify_mount(c)
        if fingerprint(current(c,app))!=plan['fingerprint']:raise RuntimeError('当前版本已改变，请重新检查版本')
        rows={x['service']:x for x in inventory(c)}
        services=[item['service'] for item in spec['images'].values()]
        if any(rows.get(s,{}).get('state') in ('paused','restarting') for s in services):raise RuntimeError('应用状态不稳定，不能升级')
        running=[s for s in services if rows.get(s,{}).get('state')=='running']
        if any(rows[s].get('health')!='healthy' for s in running):raise RuntimeError('请先处理应用健康异常')
        for item in plan['images'].values():
            from nas_images import locked_identity
            locked_identity(json.loads(command(c,['image','inspect',item['image']],30))[0],item)
        paths=[root/'config'/name for name in ('compose.env','versions.json','image-overrides.json')]
        if any(p.is_symlink() for p in paths):raise RuntimeError('Linked deployment configuration refused')
        originals={p.name:p.read_text() if p.exists() else None for p in paths}
        if not row.pop('_backup_override',False):
            row['phase']='检查云端备份';save(c,app,row)
            coverage=assess_backup(c);row['backup']=coverage
            if coverage['state']!='verified':
                row.update(state='awaiting_backup_confirmation',phase='等待确认未完整备份的升级风险',backup_confirmation=uuid.uuid4().hex,backup_confirmation_expires=time.time()+600)
                save(c,app,row);return row
        # Durable intent before any file changes: partial commits remain blocked after a crash.
        row.update(committing=True,phase='切换版本',originals=originals,running=running);save(c,app,row)
        versions=read(paths[1]);versions.update(plan['images'])
        selected=overrides(c);selected.update(plan['images'])
        env=originals['compose.env'];seen=set();lines=[]
        for line in env.splitlines():
            key=line.split('=',1)[0]
            if key in plan['images']:line=key+'='+plan['images'][key]['image'];seen.add(key)
            lines.append(line)
        if seen!=set(plan['images']):raise RuntimeError('部署环境缺少对应镜像字段')
        atomic(paths[2],selected);atomic(paths[1],versions);replace_text(paths[0],'\n'.join(lines)+'\n')
        prefix=['compose','--project-name',c['project'],'--env-file',str(paths[0]),'-f',str(root/'config/nas.yml')]
        command(c,prefix+['--profile','*','config','--quiet'],30)
        if running:
            row['phase']='等待应用就绪';save(c,app,row)
            command(c,prefix+['up','-d','--no-deps','--no-build','--pull','never','--wait','--wait-timeout','600']+running,660)
            wait_services(c,running,30)
        row.update(state='succeeded',phase='升级完成' if running else '版本已准备，应用保持关闭',finished=now(),committing=False)
        row.pop('originals',None);save(c,app,row)
    return row

def public(row):
    value={k:v for k,v in row.items() if k in ('id','app','state','phase','error','started','finished','committing','latest','current','backup','backup_confirmation')}
    if row.get('plan'):
        p=row['plan'];value['plan']={'target':p['target'],'current':list(dict.fromkeys(x['source'].rsplit(':',1)[-1] for x in p['before'].values())),'release_url':p['release_url'],'images':{k:v['image'] for k,v in p['images'].items()}}
    return value

def work(c,app,row,operation,target):
    try:
        if operation=='check':
            before=current(c,app);target=candidate(c,capability(app),target)
            number=version(target)
            row.update(latest='.'.join(map(str,number)),current=list(dict.fromkeys(x['source'].rsplit(':',1)[-1] for x in before.values())))
            save(c,app,row)
            if all(version(value)==number for value in row['current']):
                row.update(state='current',phase='已是最新版本',finished=now())
            else:
                row.update(plan=prepare(c,app,target),state='ready',phase='',finished=now())
            save(c,app,row)
        else:apply(c,app,row)
    except Exception as error:
        # No automatic rollback: the new application may have migrated its database.
        message=str(error) if isinstance(error,RuntimeError) else '升级任务失败（'+type(error).__name__+'），请检查后台日志'
        row.update(state='failed',error=message,finished=now())
        row['diagnostic']=getattr(error,'diagnostic',{'exception':type(error).__name__})
        logging.getLogger(__name__).error('Upgrade task failed: %s',json.dumps({'app':app,'task':row.get('id'),'operation':operation,**row['diagnostic']},ensure_ascii=False))
        save(c,app,row)

def action(c,data,background=True):
    app=data.get('app');spec=capability(app);op=data.get('operation')
    if op=='status':return {'upgrade':public(state(c,app))}
    if op not in ('check','apply'):raise RuntimeError('Unknown upgrade operation')
    with guard(c,app):
        old=state(c,app)
        if old.get('state') in ACTIVE:raise RuntimeError('该应用已有升级任务')
        if old.get('committing'):raise RuntimeError('上次升级未完成，需要维护者处理，不允许覆盖记录')
        if (Path(c['host'])/'state/deployment-blocked').exists():raise RuntimeError('存储保护开启，不能准备或执行升级')
        if op=='apply':
            if old.get('id')!=data.get('plan_id') or old.get('state') not in ('ready','awaiting_backup_confirmation'):raise RuntimeError('升级计划已失效，请重新检查')
            row=old
            token=data.get('backup_confirmation')
            if token is not None:
                if (old.get('state')!='awaiting_backup_confirmation' or not isinstance(token,str)
                    or token!=old.get('backup_confirmation') or time.time()>old.get('backup_confirmation_expires',0)):
                    raise RuntimeError('备份风险确认已失效，请重新检查后确认')
                row['_backup_override']=True
                row['backup_risk_accepted_at']=now()
            row.pop('backup_confirmation',None);row.pop('backup_confirmation_expires',None)
        else:
            if data.get('version'):version(data['version'])
            row={'id':uuid.uuid4().hex,'app':app}
        row.update(state='checking' if op=='check' else 'applying',phase='准备目标镜像' if op=='check' else '等待维护锁',started=now(),pid=os.getpid(),process_start=Path('/proc/self/stat').read_text().split()[21]);row.pop('error',None)
        save(c,app,row)
        if background:
            try:threading.Thread(target=work,args=(c,app,row,op,data.get('version')),daemon=True,name='upgrade-'+app).start()
            except Exception:
                row.update(state='failed',error='无法启动升级后台任务',finished=now());save(c,app,row)
                raise
    if not background:work(c,app,row,op,data.get('version'))
    return {'upgrade':public(state(c,app))}
