#!/usr/bin/env python3
"""Opt-in synthetic Git container: no NAS/host SSH credentials or published ports."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import subprocess,tempfile,json,uuid,time
from unittest.mock import patch
from nasctl import cfg,DOCKER
import nas_git
c=cfg();image=json.loads((Path(c['host'])/'config/versions.json').read_text())['NAS_SERVICES_IMAGE']['image'];name='nas-git-key-fixture-'+uuid.uuid4().hex[:10]
root=Path(c['host'])/'runtime'/name;root.mkdir(mode=0o700);state=root/'state';state.mkdir();keys=root/'authorized_keys';keys.write_text('');client=root/'fixture-client'
subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-C','synthetic-fixture','-f',str(client)],check=True)
created=False
try:
 subprocess.run(DOCKER+['run','-d','--name',name,'--label','nas.purpose=git-key-validation','--network','none','--tmpfs','/run:rw,size=16m','--tmpfs','/repos:rw,size=1m','-e','NAS_MODE=git','--mount',f'type=bind,source={state},target=/state','--mount',f'type=bind,source={keys},target=/credentials/authorized_keys,readonly',image],check=True,stdout=subprocess.DEVNULL);created=True
 for _ in range(30):
  r=subprocess.run(DOCKER+['exec',name,'test','-s','/run/sshd.pid'],capture_output=True)
  if r.returncode==0:break
  time.sleep(.2)
 else:raise RuntimeError('Fixture Git did not become ready')
 info=json.loads(subprocess.check_output(DOCKER+['inspect',name],text=True))[0];pid=info['State']['Pid']
 # Fixture-only private key goes into this synthetic container, never production.
 subprocess.run(DOCKER+['exec','-i',name,'/usr/local/bin/python','-c',"import sys;from pathlib import Path;p=Path('/run/client');p.write_bytes(sys.stdin.buffer.read());p.chmod(0o600)"],input=client.read_bytes(),check=True)
 def accepted():
  r=subprocess.run(DOCKER+['exec',name,'ssh','-i','/run/client','-o','StrictHostKeyChecking=no','-o','UserKnownHostsFile=/dev/null','-o','BatchMode=yes','nas@127.0.0.1','git-upload-pack','missing.git'],capture_output=True,text=True,timeout=10)
  # Accepted key reaches restricted Git command, rejected key never does.
  return 'Only authorized Git repository operations' in r.stderr
 assert not accepted()
 with patch('nasctl.inventory',return_value=[{'service':'git','state':'running','name':name}]):
  assert nas_git.runtime(c,client.with_suffix('.pub').read_text());assert accepted()
  assert nas_git.runtime(c,'');assert not accepted()
 assert json.loads(subprocess.check_output(DOCKER+['inspect',name],text=True))[0]['State']['Pid']==pid
 (root/'result.json').write_text(json.dumps({'state':'PASS','added_key_accepted':True,'removed_key_rejected':True,'server_pid_unchanged':True,'host_ssh_changed':False}));print('PASS: live Git key activation/revocation without restart; '+str(root))
finally:
 if created:
  subprocess.run(DOCKER+['stop','--timeout','15',name],check=True,stdout=subprocess.DEVNULL);subprocess.run(DOCKER+['rm',name],check=True,stdout=subprocess.DEVNULL)
 # No fixture private key retained in reports.
 client.unlink(missing_ok=True);client.with_suffix('.pub').unlink(missing_ok=True)
