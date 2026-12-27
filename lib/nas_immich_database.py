"""Immich-specific PostgreSQL extensions and existing-object ownership adapter."""
from nas_pg_sql import sql

def prepare(c):
    sql(c,'CREATE EXTENSION IF NOT EXISTS vchord CASCADE; CREATE EXTENSION IF NOT EXISTS earthdistance CASCADE; CREATE EXTENSION IF NOT EXISTS pg_trgm; CREATE EXTENSION IF NOT EXISTS unaccent; CREATE EXTENSION IF NOT EXISTS "uuid-ossp";', 'immich')
    # Transfer only Immich application objects, never shared objects or extension-owned objects.
    sql(c,"""BEGIN;
 ALTER SCHEMA public OWNER TO immich;
 DO $$ DECLARE r record; BEGIN
 FOR r IN SELECT c.oid,c.relname,c.relkind FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
 WHERE n.nspname='public' AND pg_get_userbyid(c.relowner)='postgres' AND c.relkind IN ('r','p','v','m','f')
 AND NOT EXISTS(SELECT FROM pg_depend d WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype='e') LOOP
 EXECUTE format('ALTER %s public.%I OWNER TO immich',CASE r.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END,r.relname); END LOOP;
 FOR r IN SELECT p.oid::regprocedure AS signature FROM pg_proc p JOIN pg_namespace n ON p.pronamespace=n.oid
 WHERE n.nspname='public' AND pg_get_userbyid(p.proowner)='postgres'
 AND NOT EXISTS(SELECT FROM pg_depend d WHERE d.classid='pg_proc'::regclass AND d.objid=p.oid AND d.deptype='e') LOOP
 EXECUTE format('ALTER FUNCTION %s OWNER TO immich',r.signature); END LOOP;
 FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON t.typnamespace=n.oid
 WHERE n.nspname='public' AND t.typtype='e' AND pg_get_userbyid(t.typowner)='postgres' LOOP
 EXECUTE format('ALTER TYPE public.%I OWNER TO immich',r.typname); END LOOP;
 END $$;
 COMMIT;""",'immich')
