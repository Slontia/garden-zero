#!/usr/bin/env python3
"""A new database resource provisions without application-specific branches."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lib'))
import nas_database as database
import nas_registry as registry

class Tests(unittest.TestCase):
 def test_registered_database_gets_private_role_and_environment(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)
   for name in ('secrets','config','state'):(root/name).mkdir()
   app={'database':'fixture_db','database_user':'fixture_db','database_environment':{'file':'fixture.env','password_key':'FIXTURE_PASSWORD'}}
   queries=[]
   def sql(c,query,database='postgres',capture=False):queries.append((database,query));return ''
   with patch.dict(registry.APPS,{'fixture':app},clear=True),patch.object(database,'sql',side_effect=sql),patch('nas_remote.endpoints',return_value={}):
    passwords=database.credentials({'host':directory});database.provision({'host':directory})
   self.assertEqual(len(passwords['fixture_db']),64)
   self.assertEqual((root/'config/fixture.env').read_text(),'FIXTURE_PASSWORD='+passwords['fixture_db']+'\n')
   joined='\n'.join(query for _,query in queries)
   self.assertIn('CREATE DATABASE fixture_db OWNER fixture_db',joined)
   self.assertIn('NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION',joined)
   self.assertIn('REVOKE ALL ON DATABASE fixture_db FROM PUBLIC',joined)
   self.assertNotIn('immich',joined)
   self.assertEqual(json.loads((root/'state/shared-postgres.json').read_text())['databases'],['fixture_db'])

 def test_unknown_adapter_fails_before_database_mutation(self):
  with patch.dict(registry.APPS,{'fixture':{'database_prepare':'not-registered'}},clear=True),patch.object(database,'sql') as sql:
   with self.assertRaises(RuntimeError):database.provision({})
   sql.assert_not_called()

 def test_current_registry_is_unambiguous(self):registry.validate()

 def test_invalid_parent_or_database_registration_is_refused(self):
  with patch.dict(registry.MODULE_POLICY['ml'],{'parent':'unknown'}):
   with self.assertRaises(RuntimeError):registry.validate()
  with patch.dict(registry.APPS['joplin'],{'database':'injected;sql'}):
   with self.assertRaises(RuntimeError):registry.validate()

if __name__=='__main__':unittest.main()
