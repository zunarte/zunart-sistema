-- Desfaz 20261216_financeiro_competencia.sql e devolve o app à estrutura de 15/12
-- (ficha com venc/valor em 'alunosFin' e baixas em 'pagamentos').
-- NADA É APAGADO: as tabelas fin_* vão para um schema de arquivo (fin_arquivo_AAAAMMDDHHMISS),
-- fora da API. Reaplicar a migração recria tudo e migra de novo a partir do legado.
-- Antes de arquivar, o que foi lançado no financeiro novo volta para o formato antigo:
--   * pagamentos manuais/Asaas não estornados  -> linhas em 'pagamentos' (id 'fin_<uuid>')
--   * ficha de cada aluno com contrato         -> 'alunosFin' com valor, dia e o vencimento em aberto
-- O formato antigo NÃO representa pagamento parcial, crédito nem estorno parcial: esses casos
-- são listados (NOTICE) para conferência manual.
-- ATENÇÃO: publicar junto o index.html anterior (o app novo grava só no financeiro novo).
begin;

drop trigger if exists dados_legado_congelado on public.dados;
drop function if exists public.zunart_legado_congelado();

do $$
declare r record; arq text := 'fin_arquivo_'||to_char(clock_timestamp() at time zone 'America/Sao_Paulo','YYYYMMDDHH24MISS_MS'); t text;
        aviso int := 0;
begin
  if to_regclass('public.fin_pagamentos') is null then raise notice 'financeiro novo não está instalado; nada a fazer'; return; end if;

  -- 1) pagamentos lançados no financeiro novo voltam para 'pagamentos' (um por pagamento; ref = vencimento mais antigo quitado)
  -- (o formato antigo aceita UMA baixa por aluno+vencimento: pagamentos da mesma parcela são somados numa linha)
  for r in
    with base as (
      select p.id, p.data_pagamento, p.forma, p.valor_bruto_centavos - p.estornado_centavos as liquido_est, p.criado_por,
             (select c.aluno_id from public.fin_alocacoes a join public.fin_cobrancas c on c.id = a.cobranca_id
               where a.pagamento_id = p.id and c.aluno_id is not null group by c.aluno_id order by sum(a.valor_centavos) desc limit 1) aluno,
             (select min(c.vencimento) from public.fin_alocacoes a join public.fin_cobrancas c on c.id = a.cobranca_id
               where a.pagamento_id = p.id and c.tipo = 'mensalidade' group by a.pagamento_id having sum(a.valor_centavos) > 0) ref,
             p.credito_livre_centavos, p.estornado_centavos
        from public.fin_pagamentos_v p
       where p.origem in ('manual','asaas') and p.valor_bruto_centavos - p.estornado_centavos > 0)
    select min(b.id::text)::uuid id, max(b.data_pagamento) data_pagamento, min(b.forma) forma, sum(b.liquido_est) liquido_est,
           min(b.criado_por) criado_por, b.aluno, b.ref, sum(b.credito_livre_centavos) credito_livre_centavos,
           sum(b.estornado_centavos) estornado_centavos, count(*) n
      from base b
     group by b.aluno, b.ref, case when b.ref is null then b.id end
  loop
    if r.aluno is null then raise notice 'REVISAR: pagamento % sem aluno (crédito puro) não voltou ao formato antigo', r.id; aviso := aviso + 1; continue; end if;
    if r.n > 1 then raise notice 'REVISAR: % pagamentos do aluno % para o vencimento % somados numa baixa antiga', r.n, r.aluno, r.ref; aviso := aviso + 1; end if;
    if r.credito_livre_centavos > 0 or r.estornado_centavos > 0 then
      raise notice 'REVISAR: pagamento % tinha crédito/estorno parcial (crédito %, estornado %)', r.id, r.credito_livre_centavos, r.estornado_centavos; aviso := aviso + 1;
    end if;
    insert into public.dados (tabela, id, dados) values ('pagamentos', 'fin_'||replace(r.id::text,'-',''),
      jsonb_build_object('id','fin_'||replace(r.id::text,'-',''), 'aluno', r.aluno, 'data', r.data_pagamento, 'valor', round(r.liquido_est/100.0, 2)::text,
        'forma', case r.forma when 'pix' then 'Pix' when 'dinheiro' then 'Dinheiro' when 'credito' then 'Cartão' when 'debito' then 'Cartão'
                              when 'boleto' then 'Boleto' when 'transferencia' then 'Transferência' else 'Pix' end,
        'taxa', 0, 'ref', r.ref, 'por', r.criado_por, 'comp_txt', 'lançado no financeiro novo (rollback 16/12)'))
    on conflict (tabela, id) do nothing;
  end loop;

  -- 2) ficha financeira (alunosFin) a partir do contrato vigente e da 1ª mensalidade em aberto
  for r in
    select k.aluno_id, k.dia_venc, coalesce(k.valor_negociado_centavos, public.fin_preco_plano(k.plano_id, public.fin_comp_de(public.fin_hoje()))) v,
           pl.tipo in ('isencao','bolsa_integral') isento,
           (select min(c.vencimento) from public.fin_cobrancas_v c where c.aluno_id = k.aluno_id and c.tipo='mensalidade' and c.situacao in ('aberta','parcial','prevista')) aberta,
           (select max(c.competencia) from public.fin_cobrancas_v c where c.aluno_id = k.aluno_id and c.tipo='mensalidade' and c.situacao in ('paga','isenta')) ultima_paga,
           exists (select 1 from public.fin_cobrancas_v c where c.aluno_id = k.aluno_id and c.situacao = 'parcial') parcial
      from public.fin_contratos k join public.fin_planos pl on pl.id = k.plano_id
     where k.fim is null
       -- só reescreve a ficha de quem teve movimento no financeiro novo (o resto continua como estava)
       and (k.origem <> 'migracao' or exists (
             select 1 from public.fin_cobrancas c where c.aluno_id = k.aluno_id
                and (c.origem <> 'migracao' or c.cancelada_em is not null or c.isenta or exists (
                      select 1 from public.fin_alocacoes a join public.fin_pagamentos p on p.id = a.pagamento_id
                       where a.cobranca_id = c.id and p.origem <> 'migracao'))))
  loop
    if r.parcial then raise notice 'REVISAR: aluno % tem mensalidade parcialmente paga (o formato antigo não representa)', r.aluno_id; aviso := aviso + 1; end if;
    insert into public.dados (tabela, id, dados) values ('alunosFin', r.aluno_id,
      jsonb_build_object('id', r.aluno_id, 'dia', r.dia_venc::text, 'isento', case when r.isento then 'TRUE' else 'FALSE' end,
        'valor', case when r.v is not null then round(r.v/100.0,2)::text else '' end,
        'venc', coalesce(r.aberta, case when r.ultima_paga is not null then public.fin_venc(public.fin_comp_add(r.ultima_paga,1), r.dia_venc) end)))
    on conflict (tabela, id) do update set dados = public.dados.dados || excluded.dados;
  end loop;

  -- 3) arquiva (move) as tabelas; nenhuma linha é apagada
  execute format('create schema %I', arq);
  execute format('revoke all on schema %I from public, anon, authenticated', arq);
  drop view if exists public.fin_creditos_v, public.fin_pagamentos_v, public.fin_cobrancas_v;
  foreach t in array array['fin_alocacoes','fin_estornos','fin_mensagens','fin_alertas','fin_pagamentos','fin_cobrancas',
    'fin_cobranca_grupos','fin_pausas','fin_contratos','fin_plano_precos','fin_planos','fin_responsaveis','fin_transferencias',
    'fin_contas','fin_hist','fin_int_eventos','fin_int_sync','fin_migracao_relatorio','fin_config'] loop
    execute format('drop trigger if exists %I on public.%I', t||'_sem_apagar', t);
    execute format('alter table public.%I set schema %I', t, arq);
  end loop;
  raise notice 'tabelas arquivadas em %; % item(ns) para revisar', arq, aviso;
end $$;

-- 4) funções do financeiro novo
do $$
declare f record;
begin
  for f in select p.oid::regprocedure sig from pg_proc p where p.pronamespace = 'public'::regnamespace and p.proname like 'fin\_%' loop
    execute format('drop function %s cascade', f.sig);
  end loop;
end $$;

commit;
