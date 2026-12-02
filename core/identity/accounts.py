"""Trusted authentik account adapter. INPUT arrives on stdin via ak shell, never argv."""
import json
from datetime import timedelta
from uuid import uuid4
from django.db import transaction
from django.utils.timezone import now
from authentik.core.models import User, Application, AuthenticatedSession
from authentik.flows.models import Flow, FlowStageBinding, FlowToken
from authentik.flows.planner import FlowPlan, ReevaluateMarker
from authentik.stages.user_login.models import UserLoginStage
from authentik.policies.expression.models import ExpressionPolicy
from authentik.policies.models import PolicyBinding
from authentik.providers.oauth2.models import ScopeMapping

with transaction.atomic():
 op=INPUT['operation']; app=Application.objects.get(slug=INPUT['provider']); tag=INPUT['tag']
 if op=='prepare':
  # Only this provider gains extra identities. Other application policies stay owner-only.
  owner=User.objects.get(uuid=INPUT['owner_sub'])
  allowed,_=ExpressionPolicy.objects.update_or_create(name='garden-accounts-'+tag,defaults={'expression':"return request.user.is_authenticated and request.user.is_active and (str(request.user.uuid) == "+repr(str(owner.uuid))+" or request.user.attributes.get('garden_account_app') == "+repr(tag)+")"})
  PolicyBinding.objects.update_or_create(target=app,order=0,defaults={'policy':allowed,'enabled':True,'timeout':30})
  email=ScopeMapping.objects.get(name='garden-'+INPUT['provider']+'-email')
  # Retain the owner's historical mapping exactly; managed identities use their own address.
  legacy=INPUT['owner_email']
  email.expression="return {'email': "+repr(legacy)+" if str(request.user.uuid) == "+repr(str(owner.uuid))+" else request.user.email, 'email_verified': True}"
  email.save()
  flow,_=Flow.objects.update_or_create(slug='garden-account-entry',defaults={'name':'零号庭院相册身份切换','title':'正在进入相册','designation':'authentication','authentication':'none','denied_action':'message'})
  # Bare URL cannot log in. Only a server-minted, restored and unexpired plan is accepted.
  deny,_=ExpressionPolicy.objects.update_or_create(name='garden-account-entry-deny',defaults={'expression':'return False'})
  PolicyBinding.objects.update_or_create(target=flow,order=0,defaults={'policy':deny,'enabled':True,'timeout':10})
  login,_=UserLoginStage.objects.update_or_create(name='garden-account-entry-login',defaults={'session_duration':'days=14','remember_me_offset':'seconds=0'})
  binding,_=FlowStageBinding.objects.update_or_create(target=flow,order=10,defaults={'stage':login,'evaluate_on_plan':False,'re_evaluate_policies':True})
  guard_expression="""from django.utils.timezone import now
p = request.context.get('flow_plan')
t = p.context.get('is_restored') if p else None
if p:
    p.context['redirect'] = '/auth/if/flow/garden-account-entry/'
if not t or t.flow.slug != 'garden-account-entry' or not t.expires or t.expires <= now():
    return False
t.user.refresh_from_db()
if not t.user.is_active:
    return False
p.context['pending_user'] = t.user
p.context['redirect'] = t.plan.context['redirect']
return True"""
  guard,_=ExpressionPolicy.objects.update_or_create(name='garden-account-entry-guard',defaults={'expression':guard_expression})
  PolicyBinding.objects.update_or_create(target=binding,order=0,defaults={'policy':guard,'enabled':True,'timeout':10})
  result={'ready':True}
 elif op=='owner':
  user=User.objects.get(uuid=INPUT['owner_sub']);result={'pk':user.pk}
 elif op=='create':
  user=User.objects.filter(username=INPUT['username']).first()
  if user and (user.attributes.get('garden_account_app')!=tag or user.email!=INPUT['email']):raise RuntimeError('Identity ownership mismatch')
  if not user:
   user=User.objects.create(username=INPUT['username'],name=INPUT['name'],email=INPUT['email'],is_active=True,attributes={'garden_account_app':tag})
   user.set_unusable_password();user.save()
  result={'pk':user.pk,'sub':str(user.uuid),'active':user.is_active}
 elif op in ('disable','restore','ticket'):
  user=User.objects.get(pk=INPUT['pk'])
  owner=str(user.uuid)==INPUT['owner_sub']
  if not owner and user.attributes.get('garden_account_app')!=tag:raise RuntimeError('Identity ownership mismatch')
  if op in ('disable','restore'):
   if owner or user.is_superuser:raise RuntimeError('Protected identity')
   user.is_active=op=='restore';user.save(update_fields=['is_active'])
   if op=='disable':
    for auth in AuthenticatedSession.objects.filter(user=user).select_related('session'):auth.session.delete()
    FlowToken.objects.filter(user=user,identifier__startswith='garden-entry-').delete()
   result={'active':user.is_active}
  else:
   if not user.is_active:raise RuntimeError('Identity is disabled')
   flow=Flow.objects.get(slug='garden-account-entry');binding=FlowStageBinding.objects.get(target=flow,order=10)
   plan=FlowPlan(flow_pk=flow.pk.hex,context={'pending_user':user,'redirect':INPUT['next']})
   plan.append(binding,ReevaluateMarker(binding=binding))
   token=FlowToken.objects.create(identifier='garden-entry-'+str(uuid4()),user=user,flow=flow,_plan=FlowToken.pickle(plan),expires=now()+timedelta(seconds=60),revoke_on_execution=True)
   result={'token':token.key}
 else:raise RuntimeError('Unsupported identity operation')
 print('GARDEN_ACCOUNT_RESULT='+json.dumps(result))
