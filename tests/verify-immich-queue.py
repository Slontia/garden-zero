#!/usr/bin/env python3
"""Opt-in isolated Valkey persistence check using the instance's pinned image.
Creates only a unique fixture container and state directory; does not touch app queues.
"""
import json,sys,time,uuid,subprocess
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
from nasctl import cfg,DOCKER
import yaml
c=cfg();host=Path(c['host']);name='garden-queue-fixture-'+uuid.uuid4().hex[:12]
work=host/'runtime'/name;work.mkdir(mode=0o700)
image=json.loads((host/'config/versions.json').read_text())['VALKEY_IMAGE']['image']
service=yaml.safe_load((Path(__file__).resolve().parents[1]/'compose/nas.yml').read_text())['services']['cache'];command=service['command']
def run(*args):return subprocess.check_output(DOCKER+list(args),text=True,stderr=subprocess.PIPE).strip()
def start():
 run('run','-d','--name',name,'--network','none','--memory','128m','--mount',f'type=bind,source={work},target=/data',image,*command)
 for _ in range(60):
  try:
   if run('exec',name,'valkey-cli','ping')=='PONG':return
  except subprocess.CalledProcessError:pass
  time.sleep(.2)
 raise RuntimeError('Fixture queue did not become ready')
try:
 start();run('exec',name,'valkey-cli','RPUSH','fixture:pending','job-1','job-2')
 # Explicitly wait for AOF fsync rather than assuming the everysec interval elapsed.
 result=run('exec',name,'valkey-cli','WAITAOF','1','0','5000')
 if result.splitlines()[0]!='1':raise RuntimeError('Fixture AOF was not flushed')
 run('stop','--time','20',name);run('rm',name);start()
 assert run('exec',name,'valkey-cli','LRANGE','fixture:pending','0','-1').splitlines()==['job-1','job-2']
 assert run('exec',name,'valkey-cli','CONFIG','GET','appendonly').splitlines()[-1]=='yes'
 run('exec',name,'sh','-c',service['healthcheck']['test'][1])
 run('exec',name,'valkey-cli','RPUSH','fixture:pending','job-3')
 assert run('exec',name,'valkey-cli','WAITAOF','1','0','5000').splitlines()[0]=='1'
 run('kill','--signal','KILL',name);run('rm',name);start()
 assert run('exec',name,'valkey-cli','LRANGE','fixture:pending','0','-1').splitlines()==['job-1','job-2','job-3']
 print('PASS: pending jobs survive graceful recreation and abrupt fixture exit after fsync; production health probe passes')
finally:
 subprocess.run(DOCKER+['rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 # Retain the small fixture AOF as evidence outside Git; no shared-state cleanup.
 print('Evidence:',work)
