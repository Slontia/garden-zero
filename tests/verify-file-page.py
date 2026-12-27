#!/usr/bin/env python3
"""Render the real file-page handler against temporary files, without credentials."""
import sys
sys.dont_write_bytecode=True
import ast,html,os,re,stat,tempfile,urllib.parse
from js_runner import run_node
from pathlib import Path
root=Path(__file__).resolve().parents[1]
tree=ast.parse((root/'web/app.py').read_text())
parts=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in ('page','safe_open')]
method=next(item for node in tree.body if isinstance(node,ast.ClassDef) and node.name=='Handler' for item in node.body if isinstance(item,ast.FunctionDef) and item.name=='files')
constants={target.id:ast.literal_eval(node.value) for node in tree.body if isinstance(node,ast.Assign) for target in node.targets if isinstance(target,ast.Name) and target.id in ('STYLE','JS')}
class Fixture:
 def send(self,status,body):self.status,self.body=status,body
 def json(self,status,body):self.status,self.body=status,body
namespace={'ASSETS':root/'web',**constants,'html':html,'os':os,'stat':stat,'urllib':urllib,'Path':lambda p:root/'web'/str(p)[5:] if str(p).startswith('/app/') else Path(p)}
with tempfile.TemporaryDirectory() as directory:
 namespace['ROOT']=directory
 for name in ['<example>.txt','folder']: (Path(directory)/name).write_text('fixture')
 (Path(directory)/'outside').symlink_to('/etc/passwd')
 exec(compile(ast.Module(body=parts,type_ignores=[]),'file-page-functions','exec'),namespace)
 exec(compile(ast.Module(body=[method],type_ignores=[]),'file-page-handler','exec'),namespace)
 handler=Fixture();namespace['files'](handler,urllib.parse.urlparse('/files'))
 run_node("const vm=require('vm'),fs=require('fs');new vm.Script(JSON.parse(fs.readFileSync(0,'utf8')).script);",{'script':re.search(r'<script>(.*?)</script>',handler.body,re.S).group(1)})
 assert handler.status==200
 assert 'id="smb-toggle"' in handler.body and 'role="switch"' in handler.body
 assert 'builtin-power' in handler.body and '/api/file-access' in handler.body
 assert 'id="file-list"' in handler.body and '&lt;example&gt;.txt' in handler.body
 assert 'class="file-name">outside' not in handler.body
 assert handler.body.count('aria-current="page"')==1
 assert 'href="/files" aria-current="page"' in handler.body
 for path in ('../etc/passwd','outside'):
  try:namespace['safe_open'](path)
  except (PermissionError,OSError):pass
  else:raise AssertionError('Unsafe path accepted')
print('PASS: rendered file page, SMB controls, navigation, escaped names and read-only path protection')
