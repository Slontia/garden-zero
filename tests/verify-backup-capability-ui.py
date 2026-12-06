#!/usr/bin/env python3
"""Execute backup capability rendering; optional explicit local Node image, no mounts/network."""
import sys
sys.dont_write_bytecode=True
import json,os,shutil,subprocess
from pathlib import Path
source=(Path(__file__).resolve().parents[1]/'web/backups.js').read_text()
source=source[source.index('function renderCloud(cloud='):source.index('function openCloudAccount(')]
script=r'''
const assert=require('assert');let raw='';process.stdin.on('data',s=>raw+=s);process.stdin.on('end',()=>{
const elements={'#cloud-accounts':{replaceChildren(){}},'#cloud-state':{hidden:true,textContent:''},'#cloud-add':{disabled:false}};
global.document={querySelector:k=>elements[k]};eval(JSON.parse(raw));
renderCloud({prepared:true,capability:{available:false,reason:'当前存储不支持此备份能力'}},false);
assert.equal(elements['#cloud-add'].disabled,true);assert.equal(elements['#cloud-state'].hidden,false);
assert.equal(elements['#cloud-state'].textContent,'当前存储不支持此备份能力');
renderCloud({prepared:true,accounts:[],capability:{available:true}},false);
assert.equal(elements['#cloud-add'].disabled,false);
renderCloud({prepared:true,accounts:[]},true);assert.equal(elements['#cloud-add'].disabled,true);
console.log('PASS: unavailable reason visible, action disabled, refresh recovery and storage protection preserved');
});
'''
node=shutil.which('node')
if node:command=[node,'-e',script]
elif len(sys.argv)==2:
    command=['docker','--host',f'unix:///run/user/{os.getuid()}/docker.sock','run','--rm','--pull=never','-i','--network','none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges:true','--memory=128m','--entrypoint','node',sys.argv[1],'-e',script]
else:raise SystemExit('Install Node or supply an explicit already-local Node image for isolated testing')
result=subprocess.run(command,input=json.dumps(source),text=True,capture_output=True)
if result.returncode:raise SystemExit(result.stderr)
print(result.stdout.strip())
