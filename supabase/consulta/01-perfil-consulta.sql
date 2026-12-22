-- RASCUNHO. Aplicar somente após conferência do projeto real, ensaio e autorização.
-- Não insere equipe, não altera fichas, regras de matrícula ou financeiro.
begin;
-- O projeto original usa dados JSONB e políticas de membros. Não implantar
-- sobre uma estrutura desconhecida ou com RPCs privilegiadas inesperadas.
do $$
begin
 if exists(select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace
   where n.nspname='public' and c.relname in ('equipe','dados','comprovantes','log') and not c.relrowsecurity)
   or (select count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relname in ('equipe','dados','comprovantes','log'))<>4 then
   raise exception 'Confira as quatro tabelas e a RLS antes de implantar.';
 end if;
 if exists(select 1 from pg_policies where schemaname='public' and tablename in ('equipe','dados','comprovantes','log')
   and (coalesce(qual,'')||coalesce(with_check,'')) !~ 'sou_(membro|admin)') then
   raise exception 'Política sem verificação de membro: revisar antes.';
 end if;
 -- Fingerprint das 88 rotinas que a role authenticated consegue chamar,
 -- conferido na produção e reconstruído com as seis migrações versionadas.
 if (select md5(string_agg(p.proname||chr(40)||pg_get_function_identity_arguments(p.oid)||chr(41)||chr(61)||md5(regexp_replace(trim(p.prosrc),'[[:space:]]+',' ','g')),chr(44) order by p.proname,pg_get_function_identity_arguments(p.oid))) from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public' and p.prorettype<>'trigger'::regtype and has_function_privilege('authenticated',p.oid,'EXECUTE') and not exists(select 1 from pg_depend d where d.classid='pg_proc'::regclass and d.objid=p.oid and d.deptype='e')) is distinct from 'e6ba7d81855739fad8375388dcaa0216' then
  raise exception 'Rotinas diferentes da base auditada: revisar antes de criar consultor.';
 end if;
 if exists(select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind in ('r','p') and not c.relrowsecurity and has_table_privilege('authenticated',c.oid,'SELECT')) or exists(select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind='v' and has_table_privilege('authenticated',c.oid,'SELECT') and not coalesce(c.reloptions @> array['security_invoker=true'],false)) then
  raise exception 'Tabela ou visão fora da proteção de linha: revisar.';
 end if;
end $$;
-- A função de manutenção antiga não é chamada pelo app. Apenas o dono do
-- banco/serviço de manutenção conserva execução; consulta não pode excluir log.
revoke execute on function public.limpar_log() from public, anon, authenticated;
-- A API não expõe TRUNCATE. Retirar o privilégio evita uso fora da RLS.
revoke truncate on public.dados,public.equipe,public.comprovantes,public.log from public,anon,authenticated;
create schema if not exists zunart_consulta;
revoke all on schema zunart_consulta from public,anon,authenticated;
grant usage on schema zunart_consulta to authenticated;
create table if not exists zunart_consulta.perfis (
 uid uuid primary key references auth.users(id) on delete cascade,
 nome text not null check(char_length(nome) between 1 and 100),
 ativo boolean not null default true,
 criado_em timestamptz not null default now()
);
alter table zunart_consulta.perfis enable row level security;
revoke all on table zunart_consulta.perfis from public,anon,authenticated;
-- Conversão defensiva da lista antiga, que pode ser JSON serializado em texto.
create or replace function zunart_consulta.lista_ids(valor jsonb) returns jsonb
language plpgsql immutable set search_path=pg_catalog as $$
declare arr jsonb;
begin
 if jsonb_typeof(valor)='array' then arr:=valor;
 elsif jsonb_typeof(valor)='string' then
  begin arr:=(valor#>>'{}')::jsonb; exception when invalid_text_representation then return '[]'::jsonb; end;
 end if;
 if jsonb_typeof(arr) is distinct from 'array' then return '[]'::jsonb; end if;
 return coalesce((select jsonb_agg(v) from jsonb_array_elements(arr) v where jsonb_typeof(v)='string' and v#>>'{}' ~ '^[A-Za-z0-9_-]{1,64}$'),'[]'::jsonb);
end $$;
revoke all on function zunart_consulta.lista_ids(jsonb) from public,anon,authenticated;
-- Privileged read in private schema: authorization by trusted Auth UUID,
-- no dynamic SQL, explicit allowed columns, no raw JSON or customer contacts.
create or replace function zunart_consulta.ler() returns jsonb
language plpgsql stable security definer set search_path=pg_catalog as $$
declare perfil text;
begin
 if auth.uid() is null then raise exception 'Acesso não autorizado' using errcode='42501'; end if;
 select p.nome into perfil from zunart_consulta.perfis p where p.uid=auth.uid() and p.ativo;
 if perfil is null or public.sou_membro() then raise exception 'Acesso não autorizado' using errcode='42501'; end if;
 return jsonb_build_object(
  'nome',perfil,
  'alunos',coalesce((select jsonb_agg(jsonb_build_object(
    'id',d.id,'nome',left(coalesce(d.dados->>'nome','Aluno'),150),
    'turma',left(coalesce(d.dados->>'turma',''),64),
    'ativo',lower(coalesce(d.dados->>'ativo','false')) in ('true','1','sim','verdadeiro')
  ) order by d.dados->>'nome',d.id) from public.dados d where d.tabela='alunos'),'[]'::jsonb),
  'turmas',coalesce((select jsonb_agg(jsonb_build_object(
   'id',d.id,'grupo',left(coalesce(d.dados->>'grupo',''),80),'faixa',left(coalesce(d.dados->>'faixa',''),40),
   'dias',left(coalesce(d.dados->>'dias',''),60),'hora',left(coalesce(d.dados->>'hora',''),20),
   'ano',left(coalesce(d.dados->>'ano',''),4)
  ) order by d.dados->>'ano',d.dados->>'hora',d.id) from public.dados d where d.tabela='turmas'),'[]'::jsonb),
  'chamadas',coalesce((select jsonb_agg(jsonb_build_object(
   'id',d.id,'turma',left(coalesce(d.dados->>'turma',''),64),'data',d.dados->>'data',
   'presentes',zunart_consulta.lista_ids(d.dados->'presentes'),
   'ausentes',zunart_consulta.lista_ids(d.dados->'ausentes'),
   'justificadas',zunart_consulta.lista_ids(d.dados->'justificadas')
  ) order by d.dados->>'data' desc,d.id) from public.dados d where d.tabela='chamadas'
   and d.dados->>'data' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'),'[]'::jsonb)
 );
end $$;
revoke all on function zunart_consulta.ler() from public,anon,authenticated;
grant execute on function zunart_consulta.ler() to authenticated;
-- PostgREST entry point: invoker, no privileged logic here.
create or replace function public.zunart_consulta_leitura() returns jsonb
language sql stable security invoker set search_path=pg_catalog as $$ select zunart_consulta.ler() $$;
revoke all on function public.zunart_consulta_leitura() from public,anon,authenticated;
grant execute on function public.zunart_consulta_leitura() to authenticated;
commit;
