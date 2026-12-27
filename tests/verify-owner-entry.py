#!/usr/bin/env python3
"""Owner-entry password decisions use the actual browser, not the staged identity."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

class Tests(unittest.TestCase):
 def decision(self,browser):
  tree=ast.parse((Path(__file__).resolve().parents[1]/'identity/setup.py').read_text())
  expression=next(n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str) and 'request.http_request.user' in n.value)
  owner=NS(pk=1,is_active=True,is_authenticated=True)
  request=NS(user=owner,http_request=NS(user=browser),context={'flow_plan':NS(context={})})
  scope={'request':request,'ak_user_by':lambda **kw:owner}
  exec('def evaluate():\n'+''.join(' '+line+'\n' for line in expression.splitlines()),scope)
  decision=scope['evaluate']()
  self.assertIs(request.context['flow_plan'].context['pending_user'],owner)
  return decision
 def test_password_stage_is_kept_in_cached_plans(self):
  tree=ast.parse((Path(__file__).resolve().parents[1]/'identity/setup.py').read_text())
  binding=next(n for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Tuple) and any(isinstance(v,ast.Name) and v.id=='entry_password' for v in t.elts) for t in n.targets))
  defaults=next(k.value for k in binding.value.keywords if k.arg=='defaults')
  options={k.value:v for k,v in zip(defaults.keys,defaults.values)}
  self.assertFalse(ast.literal_eval(options['evaluate_on_plan']))
  self.assertTrue(ast.literal_eval(options['re_evaluate_policies']))
 def test_anonymous_browser_cannot_reuse_pending_owner(self):
  self.assertTrue(self.decision(NS(pk=None,is_authenticated=False)))
 def test_album_browser_must_authenticate_owner(self):
  self.assertTrue(self.decision(NS(pk=2,is_authenticated=True)))
 def test_owner_browser_reuses_authenticated_identity(self):
  self.assertFalse(self.decision(NS(pk=1,is_authenticated=True)))
if __name__=='__main__':unittest.main()
