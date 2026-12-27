"""Run isolated JavaScript checks without depending on an enabled NAS application."""
import sys
sys.dont_write_bytecode=True
from instance_paths import host_path, source_path, configuration
from nas_runtime import docker
import json,shutil,subprocess,os
from pathlib import Path

def run_node(script,payload):
 node=shutil.which('node')
 if node:command=[node,'-e',script]
 else:
  if os.environ.get('GARDEN_TEST_ISOLATED')=='1':raise RuntimeError('Node.js required for isolated tests; live Docker fallback refused')
  image=json.loads((host_path() / 'config/versions.json').read_text())['IMMICH_SERVER_IMAGE']['image']
  command=docker(configuration())+['run','--pull=never','--rm','-i','--network','none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--memory=128m','--entrypoint','node',image,'-e',script]
 result=subprocess.run(command,input=json.dumps(payload),capture_output=True,text=True)
 if result.returncode:raise RuntimeError(result.stderr.strip())
 return result.stdout
