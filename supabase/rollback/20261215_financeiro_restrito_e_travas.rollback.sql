-- Desfaz 20261215_financeiro_restrito_e_travas.sql e volta ao estado PRESUMIDO da produção
-- (supabase/base-local/02_deltas_producao_presumidos.sql).
-- ATENÇÃO: o index.html novo grava em alunosFin. Rollback do banco exige voltar o app junto. Se a consulta de conferência
-- mostrar outro texto para comp_editar/tabela_restrita, ajustar aqui antes de usar.
begin;

drop trigger if exists dados_trava_vaga on public.dados;
drop trigger if exists dados_guarda_financeiro on public.dados;
drop trigger if exists dados_ficha_sem_financeiro on public.dados;
drop trigger if exists dados_apaga_fin_do_aluno on public.dados;
drop function if exists public.zunart_trava_vaga();
drop function if exists public.zunart_guarda_financeiro();
drop function if exists public.zunart_ficha_sem_financeiro();
drop function if exists public.zunart_apaga_fin_do_aluno();

-- devolve o financeiro para dentro da ficha e apaga alunosFin
update public.dados a set dados = a.dados || (f.dados - 'id')
  from public.dados f where a.tabela = 'alunos' and f.tabela = 'alunosFin' and f.id = a.id;
delete from public.dados where tabela = 'alunosFin';
drop function if exists public.zunart_fin_campos();
drop function if exists public.zunart_ativo(jsonb);
drop index if exists public.dados_pagamento_parcela_uniq;

create or replace function public.tabela_restrita(t text) returns boolean
language sql immutable as $$ select t in ('gastos','parceiros','parcPag','eventos') $$;

-- leitura de dados volta à política original do schema.sql
drop policy if exists dados_ler on public.dados;
create policy dados_ler on public.dados for select to authenticated
  using (public.sou_membro() and (not public.tabela_restrita(tabela) or public.sou_admin()));
drop function if exists public.zunart_config_restrita(text, text);
-- obs.: mensagens que tiveram a chave trocada por {pix} continuam com {pix} (o app preenche igual)

drop policy if exists comp_ler    on public.comprovantes;
drop policy if exists comp_gravar on public.comprovantes;
drop policy if exists comp_editar on public.comprovantes;
create policy comp_ler    on public.comprovantes for select to authenticated using (public.sou_membro());
create policy comp_gravar on public.comprovantes for insert to authenticated with check (public.sou_membro());
create policy comp_editar on public.comprovantes for update to authenticated
  using (public.sou_membro()) with check (public.sou_membro());

commit;
