#!/usr/bin/env python3
"""Render source-only ingress link fixture; no NAS containers, credentials or data used."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import json
from nas_apps import snapshot
from nasctl import MODULES
root=Path(__file__).resolve().parents[2];web=root/'core/web';c={'remote_access':{'provider':'external','origins':{'meta':'https://nas.example.test','immich':'https://photos.example.test','knowledge':'https://notes.example.test'}}}
modules={key:{'state':'ready','containers':[{'state':'running','health':'healthy','service':service} for service in services]} for key,services in MODULES.items()}
data={'apps':snapshot(c,modules,{'ml_preference':True}),'docker':'ready','storage_blocked':False,'operations':{},'sso':{'enabled':False},'git':{'repositories':[]},'syncthing':{},'data_access':{'state':'verified','rules':[]}}
script='\n'.join(line for line in (web/'dashboard.js').read_text().splitlines() if not line.startswith('decorateIcons();refresh();'))
body=(web/'dashboard.html').read_text().replace('<!--NAVIGATION-->',(web/'navigation.html').read_text())
html='<html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>*{box-sizing:border-box}body{margin:0;font:14px system-ui}'+(web/'meta.css').read_text()+'</style><body class="dashboard"><main>'+body+'</main><script>function canonicalApp(v){return v}</script><script>'+(web/'management.js').read_text()+'</script><script>'+script+'</script><script>window.viewStatus='+json.dumps(data,ensure_ascii=False)+';renderApps(window.viewStatus);window.fixtureReady=true;</script></body></html>'
path=root/'system/runtime/ingress-ui-fixture.html';path.write_text(html);print('Source-only browser fixture ready.')
