-- Conferência de produção, SÓ LEITURA, em transação READ ONLY.
-- Devolve apenas definições de políticas/funções e CONTAGENS. Nenhuma linha de aluno,
-- imagem, contato, comprovante, chave Pix ou credencial sai daqui.
begin transaction read only;
with
pol as (
  select 'politica ' || tablename || '.' || policyname as item,
         cmd || ' roles=' || array_to_string(roles, ',') || ' permissiva=' || permissive
         || ' using=' || coalesce(qual, '-') || ' check=' || coalesce(with_check, '-') as valor
    from pg_policies where schemaname = 'public'),
rls as (
  select 'rls ' || c.relname, case when c.relrowsecurity then 'ligado' else 'DESLIGADO' end
         || case when c.relforcerowsecurity then ' (forçado)' else '' end
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'public' and c.relkind = 'r'),
fun as (
  select 'funcao ' || p.proname,
         case when p.proname in ('tabela_restrita','sou_membro','sou_admin','meu_email')
              then regexp_replace(pg_get_functiondef(p.oid), '\s+', ' ', 'g')
              else 'definer=' || p.prosecdef end
    from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname = 'public'),
trg as (
  select 'gatilho ' || tgrelid::regclass::text || '.' || tgname, pg_get_triggerdef(oid)
    from pg_trigger where not tgisinternal
     and tgrelid in ('public.dados'::regclass, 'public.comprovantes'::regclass, 'public.equipe'::regclass)),
grt as (
  select 'grant ' || grantee || ' em ' || table_name, string_agg(privilege_type, ',' order by privilege_type)
    from information_schema.role_table_grants
   where table_schema = 'public' and grantee in ('anon','authenticated','public','PUBLIC')
   group by grantee, table_name),
cnt as (
  select 'contagem dados.' || tabela, count(*)::text from public.dados group by tabela
  union all select 'contagem comprovantes (total)', count(*)::text from public.comprovantes
  union all select 'contagem comprovantes foto_', count(*)::text from public.comprovantes where id like 'foto\_%'
  union all select 'contagem equipe ' || papel || ' ativo=' || ativo, count(*)::text from public.equipe group by papel, ativo
  union all select 'contagem log', count(*)::text from public.log),
mig as (
  select 'parcelas com baixa duplicada', count(*)::text from (
    select 1 from public.dados where tabela = 'pagamentos' and coalesce(dados->>'ref','') <> ''
     group by dados->>'aluno', dados->>'ref' having count(*) > 1) x
  union all select 'pagamentos sem ref (fora do índice único)', count(*)::text
    from public.dados where tabela = 'pagamentos' and coalesce(dados->>'ref','') = ''
  union all select 'turmas acima do limite', count(*)::text from (
    select t.id from public.dados t left join public.dados a
      on a.tabela = 'alunos' and a.dados->>'turma' = t.id and coalesce(a.dados->>'ativo','') ~* '^(true|verdadeiro|sim|1)$'
     where t.tabela = 'turmas' group by t.id, t.dados->>'cap'
    having count(a.id) > case when t.dados->>'cap' ~ '^\s*\d+([.,]\d+)?\s*$' then replace(t.dados->>'cap', ',', '.')::numeric else 0 end) y
  union all select 'turmas com limite vazio ou não numérico', count(*)::text
    from public.dados where tabela = 'turmas' and coalesce(dados->>'cap','') !~ '^\s*\d+([.,]\d+)?\s*$'
  union all select 'linhas alunosFin já existentes', count(*)::text from public.dados where tabela = 'alunosFin'
  union all select 'fichas com campos financeiros (a mover)', count(*)::text
    from public.dados where tabela = 'alunos' and dados ?| array['valor','venc','isento','dia','cobrado']
  union all select 'funcoes zunart_* já existentes', count(*)::text
    from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname = 'public' and p.proname like 'zunart\_%'
  union all select 'indice dados_pagamento_parcela_uniq já existe', (count(*) > 0)::text
    from pg_indexes where schemaname = 'public' and indexname = 'dados_pagamento_parcela_uniq'
  union all select 'config ids', string_agg(id, ',' order by id) from public.dados where tabela = 'config'
  union all select 'config pix preenchida', (count(*) > 0)::text
    from public.dados where tabela = 'config' and id = 'pix' and coalesce(dados #>> '{}', '') <> ''
  union all select 'templates com chave Pix literal', coalesce((
    select (position(k.dados #>> '{}' in m.dados::text) > 0)::text
      from public.dados m, public.dados k
     where m.tabela = 'config' and m.id = 'msgs' and k.tabela = 'config' and k.id = 'pix'
       and coalesce(k.dados #>> '{}', '') <> ''), 'sem msgs ou sem pix')),
sto as (
  select 'storage buckets', count(*)::text from storage.buckets
  union all select 'storage objects', count(*)::text from storage.objects),
amb as (
  select 'banco', current_database() || ' · ' || split_part(version(), ' ', 2)
  union all select 'transacao somente leitura', current_setting('transaction_read_only'))
select * from amb
union all select * from pol union all select * from rls union all select * from fun
union all select * from trg union all select * from grt union all select * from cnt
union all select * from mig union all select * from sto
order by 1;
rollback;
