-- Rodar no SQL Editor da produção ANTES de aplicar a migração. Só lê, não altera nada.
-- Serve para confirmar se a produção está igual à base usada nos testes locais.
select tablename, policyname, cmd, roles, qual, with_check
  from pg_policies where schemaname = 'public' order by tablename, policyname;

select p.proname, pg_get_functiondef(p.oid)
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public'
   and p.proname in ('tabela_restrita','sou_membro','sou_admin','meu_email','carimbo','registrar_log')
 order by 1;

select tgname, tgrelid::regclass from pg_trigger where not tgisinternal and tgrelid in ('public.dados'::regclass,'public.comprovantes'::regclass);

-- parcelas com mais de uma baixa (precisa dar zero para criar o índice único)
select dados->>'aluno' aluno, dados->>'ref' ref, count(*)
  from public.dados where tabela = 'pagamentos' and coalesce(dados->>'ref','') <> ''
 group by 1,2 having count(*) > 1;

-- turmas acima do limite hoje (a trava só age em matrícula/troca/reativação novas)
select t.id, t.dados->>'cap' cap, count(a.id) ativos
  from public.dados t left join public.dados a
    on a.tabela = 'alunos' and a.dados->>'turma' = t.id and a.dados->>'ativo' ~* '^(true|verdadeiro|sim|1)$'
 where t.tabela = 'turmas' group by 1,2 having count(a.id) > case when t.dados->>'cap' ~ '^\s*\d+([.,]\d+)?\s*$' then replace(t.dados->>'cap',',','.')::numeric else 0 end;

-- tabela nova da migração: precisa dar 0 antes de aplicar (nome não pode estar em uso)
select count(*) as linhas_alunosFin from public.dados where tabela = 'alunosFin';
-- quantas fichas têm campos financeiros que a migração vai mover
select count(*) as fichas_com_financeiro from public.dados
 where tabela = 'alunos' and dados ?| array['valor','venc','isento','dia','cobrado'];

-- configuração: quais registros existem e se as mensagens têm a chave Pix escrita (mostra só sim/não)
select id from public.dados where tabela = 'config' order by id;
select m.id, position(k.dados #>> '{}' in m.dados::text) > 0 as mensagens_tem_chave_escrita
  from public.dados m, public.dados k
 where m.tabela = 'config' and m.id = 'msgs' and k.tabela = 'config' and k.id = 'pix';

-- ===================== conferências extras (pedido de homologação 15/12) =====================
-- definição vigente de comp_editar (o texto aplicado em 14/12 não ficou guardado)
select policyname, cmd, roles, permissive, qual, with_check
  from pg_policies where schemaname = 'public' and tablename = 'comprovantes' and policyname = 'comp_editar';

-- políticas que podem AMPLIAR acesso: liberadas para anon/public, sempre verdadeiras,
-- ou que não passam por sou_membro()/sou_admin()
select tablename, policyname, cmd, roles, qual, with_check
  from pg_policies
 where schemaname = 'public'
   and ( roles && array['anon','public']::name[]
      or coalesce(qual,'') in ('true','(true)') or coalesce(with_check,'') in ('true','(true)')
      or (coalesce(qual,'') || coalesce(with_check,'')) !~ '(sou_membro|sou_admin)' );

-- tabelas do schema public sem RLS ligado
select relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
 where n.nspname = 'public' and c.relkind = 'r' and not c.relrowsecurity;

-- funções security definer no schema public (qualquer uma nova além das do schema.sql merece revisão)
select p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public' and p.prosecdef order by 1;

-- nomes que a migração vai usar e não podem existir antes
select proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
 where n.nspname = 'public' and proname like 'zunart\_%';
select indexname from pg_indexes where schemaname = 'public' and indexname = 'dados_pagamento_parcela_uniq';

-- BACKUP: não se confere por SQL. Antes de aplicar, no painel do projeto:
--   Database → Backups (ver se há backup do dia; plano Free não tem restauração pontual)
--   e baixar o backup do app (Ajustes → Baixar backup, só dados, sem fotos/comprovantes).
