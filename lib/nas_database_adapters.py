"""Registered third-party schema preparation adapters."""
def validate(name):
 if name not in ('immich',):raise RuntimeError('Unknown database preparation adapter: '+name)

def prepare(name,c):
 validate(name)
 if name=='immich':
  from nas_immich_database import prepare as apply
  return apply(c)
 raise RuntimeError('Unknown database preparation adapter: '+name)
