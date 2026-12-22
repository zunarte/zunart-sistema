-- Consulta de metadados; zero linhas pessoais ou financeiras.
begin transaction read only;
select tablename,policyname,cmd,roles,qual,with_check from pg_policies where schemaname='public' order by tablename,policyname;
select n.nspname,c.relname,c.relrowsecurity from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind in ('r','p','v') order by c.relname;
select p.proname,pg_get_function_identity_arguments(p.oid) argumentos,p.prosecdef,has_function_privilege('authenticated',p.oid,'EXECUTE') auth_pode,has_function_privilege('anon',p.oid,'EXECUTE') anon_pode
from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public' order by p.proname;
select pg_get_functiondef('public.sou_membro()'::regprocedure),pg_get_functiondef('public.sou_admin()'::regprocedure);
rollback;
