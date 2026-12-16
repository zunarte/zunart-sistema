-- =====================================================================
-- Zunart · migração 2026-12-15 · NÃO APLICADA EM PRODUÇÃO (para revisão)
-- Antes de aplicar: rodar supabase/consulta-producao-somente-leitura.sql e conferir
-- se a produção bate com supabase/base-local/ (a política comp_editar foi reconstruída
-- dos registros, o texto exato não ficou guardado).
-- Desfazer: supabase/rollback/20261215_financeiro_restrito_e_travas.rollback.sql
--   (fica FORA de migrations/ de propósito: ferramentas de migração aplicam tudo que está lá)
--
-- O que muda
--  A) pagamentos passam a ser só do admin (ler, criar, alterar, apagar).
--  B) comprovantes: equipe só lê/cria/altera FOTO de aluno (id 'foto_<aluno>');
--     comprovante financeiro (id = id do pagamento) fica só com o admin.
--  C) valor, vencimento, isento, dia e aviso de cobrança saem da ficha do aluno
--     (tabela 'alunos') e vão para a linha 'alunosFin', restrita ao admin.
--     A equipe deixa de RECEBER esses campos na leitura direta da ficha.
--     Linha de aluno com esses campos passa a ser recusada (app antigo).
--  D) uma baixa por parcela: índice único (aluno + vencimento de referência).
--  E) vaga: matrícula, troca de turma ou reativação travam a turma e conferem o limite.
--  F) config 'valorPadrao' (mensalidade padrão) e 'pix' (chave Pix): só o admin lê.
--     Gravar config já era só do admin. Mensagens que tenham a chave escrita passam a usar {pix}.
-- ORDEM DE IMPLANTAÇÃO: aplicar esta migração e publicar o index.html novo juntos.
--  App antigo depois da migração: lê a ficha sem valor/vencimento e qualquer gravação
--  de aluno é recusada (ZUNART_APP_DESATUALIZADO) até tocar em 🔄 — não perde dado.
-- =====================================================================
begin;

-- pré-checagem: não cria o índice se já houver parcela com duas baixas
do $$
declare n int;
begin
  select count(*) into n from (
    select 1 from public.dados
     where tabela = 'pagamentos' and coalesce(dados->>'ref','') <> ''
     group by dados->>'aluno', dados->>'ref' having count(*) > 1) x;
  if n > 0 then
    raise exception 'ZUNART: % parcela(s) com mais de uma baixa. Resolva antes de aplicar (consulta no arquivo de conferência).', n;
  end if;
end $$;

-- A) pagamentos só admin
create or replace function public.tabela_restrita(t text) returns boolean
language sql immutable as $$ select t in ('gastos','parceiros','parcPag','eventos','pagamentos','alunosFin') $$;

-- B) comprovantes: fotos para membros, comprovante financeiro só admin
drop policy if exists comp_ler    on public.comprovantes;
drop policy if exists comp_gravar on public.comprovantes;
drop policy if exists comp_editar on public.comprovantes;
create policy comp_ler on public.comprovantes for select to authenticated
  using (public.sou_admin() or (public.sou_membro() and id like 'foto\_%'));
create policy comp_gravar on public.comprovantes for insert to authenticated
  with check (public.sou_admin() or (public.sou_membro() and id like 'foto\_%'));
create policy comp_editar on public.comprovantes for update to authenticated
  using      (public.sou_admin() or (public.sou_membro() and id like 'foto\_%'))
  with check (public.sou_admin() or (public.sou_membro() and id like 'foto\_%'));
-- comp_apagar continua: só admin

-- C) campos financeiros fora da ficha
drop trigger if exists dados_guarda_financeiro on public.dados;   -- versão anterior desta proposta
drop function if exists public.zunart_guarda_financeiro();

create or replace function public.zunart_fin_campos() returns text[]
language sql immutable as $$ select array['valor','venc','isento','dia','cobrado'] $$;

-- move o que já existe: cria/atualiza alunosFin e limpa a ficha
insert into public.dados (tabela, id, dados)
select 'alunosFin', a.id,
       (select coalesce(jsonb_object_agg(k, a.dados->k), '{}'::jsonb)
          from unnest(public.zunart_fin_campos()) k where a.dados ? k) || jsonb_build_object('id', a.id)
  from public.dados a
 where a.tabela = 'alunos' and a.dados ?| public.zunart_fin_campos()
on conflict (tabela, id) do update set dados = public.dados.dados || excluded.dados;
update public.dados set dados = dados - public.zunart_fin_campos()
 where tabela = 'alunos' and dados ?| public.zunart_fin_campos();

-- a ficha não aceita mais campos financeiros (quem manda é app antigo)
create or replace function public.zunart_ficha_sem_financeiro() returns trigger
language plpgsql as $$
begin
  if new.tabela = 'alunos' and new.dados ?| public.zunart_fin_campos() then
    raise exception 'ZUNART_APP_DESATUALIZADO: linha de aluno não aceita campos financeiros (use alunosFin)'
      using errcode = 'P0001';
  end if;
  return new;
end $$;
drop trigger if exists dados_ficha_sem_financeiro on public.dados;
create trigger dados_ficha_sem_financeiro before insert or update on public.dados
for each row execute function public.zunart_ficha_sem_financeiro();

-- apagar aluno apaga o financeiro dele (a equipe pode apagar aluno, mas não enxerga alunosFin)
create or replace function public.zunart_apaga_fin_do_aluno() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if old.tabela = 'alunos' then
    delete from public.dados where tabela = 'alunosFin' and id = old.id;
  end if;
  return null;
end $$;
drop trigger if exists dados_apaga_fin_do_aluno on public.dados;
create trigger dados_apaga_fin_do_aluno after delete on public.dados
for each row execute function public.zunart_apaga_fin_do_aluno();

-- F) mensalidade padrão e chave Pix: leitura só do admin (registros separados em config)
create or replace function public.zunart_config_restrita(t text, i text) returns boolean
language sql immutable as $$ select t = 'config' and i in ('valorPadrao','pix') $$;

drop policy if exists dados_ler on public.dados;
create policy dados_ler on public.dados for select to authenticated
  using (public.sou_membro() and (
          (not public.tabela_restrita(tabela) and not public.zunart_config_restrita(tabela, id))
          or public.sou_admin()));
-- inserir/alterar/apagar config já é só admin (dados_inserir/editar/apagar excluem tabela 'config')

-- mensagens (config 'msgs', lida pela equipe) não podem carregar a chave escrita
update public.dados m
   set dados = replace(m.dados::text, k.chave, '{pix}')::jsonb
  from (select dados #>> '{}' as chave from public.dados where tabela = 'config' and id = 'pix') k
 where m.tabela = 'config' and m.id = 'msgs'
   and length(k.chave) >= 4 and k.chave !~ '["\\]'
   and position(k.chave in m.dados::text) > 0;

-- D) uma baixa por parcela (aluno + vencimento de referência). Baixas antigas sem ref não entram.
create unique index if not exists dados_pagamento_parcela_uniq
  on public.dados ((dados->>'aluno'), (dados->>'ref'))
  where tabela = 'pagamentos' and coalesce(dados->>'ref','') <> '';

-- E) trava de vaga (mesma regra do app: ativos na turma >= limite = lotada)
create or replace function public.zunart_ativo(j jsonb) returns boolean
language sql immutable as $$ select coalesce(j->>'ativo','') ~* '^(true|verdadeiro|sim|1)$' $$;

create or replace function public.zunart_trava_vaga() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  antigo jsonb; t_dados jsonb; cap_txt text; cap numeric; n int; tid text;
begin
  if new.tabela <> 'alunos' or not public.zunart_ativo(new.dados) then return new; end if;
  tid := new.dados->>'turma';
  if coalesce(tid,'') = '' then return new; end if;
  select d.dados into antigo from public.dados d where d.tabela = 'alunos' and d.id = new.id;
  -- só confere quando entra na turma: matrícula, troca de turma ou reativação
  if antigo is not null and antigo->>'turma' is not distinct from tid and public.zunart_ativo(antigo) then
    return new;
  end if;
  -- trava a linha da turma: duas matrículas na mesma turma passam uma de cada vez
  select d.dados into t_dados from public.dados d where d.tabela = 'turmas' and d.id = tid for update;
  if t_dados is null then return new; end if;            -- turma inexistente: o app já bloqueia
  cap_txt := coalesce(t_dados->>'cap','');
  if cap_txt = '' then cap := 0;                          -- app: limite vazio conta como 0
  elsif cap_txt ~ '^\s*\d+([.,]\d+)?\s*$' then cap := replace(cap_txt, ',', '.')::numeric;
  else return new; end if;                                -- limite não numérico: app não bloqueia
  select count(*) into n from public.dados d
   where d.tabela = 'alunos' and d.id <> new.id and d.dados->>'turma' = tid and public.zunart_ativo(d.dados);
  if n >= cap then
    raise exception 'ZUNART_TURMA_LOTADA: turma % com % de % vagas ocupadas', tid, n, cap
      using errcode = 'P0001';
  end if;
  return new;
end $$;
drop trigger if exists dados_trava_vaga on public.dados;
create trigger dados_trava_vaga before insert or update on public.dados
for each row execute function public.zunart_trava_vaga();

revoke all on function public.zunart_apaga_fin_do_aluno() from public, anon, authenticated;
revoke all on function public.zunart_trava_vaga() from public, anon, authenticated;

commit;
