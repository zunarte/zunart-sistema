-- =====================================================================
-- Zunart · RECUPERAÇÃO EXPLÍCITA depois de rollback + reaplicação (NUNCA rodar em produção sem ensaio e aprovação)
--
-- Os rollbacks 20261217/20261218 não apagam: movem tabela de preços, irmãos, recusas, colunas de preço dos contratos,
-- chaves das taxas, configs e Receitas Extras para schemas fin_arquivo_precos_<ts> / fin_arquivo_2027_<ts>.
-- Reaplicar as migrações recria as tabelas VAZIAS (ou só com as sementes). Este procedimento devolve o arquivado:
--   * usa o arquivo MAIS RECENTE de cada tipo;
--   * mantém os ids originais (vínculos de parcelas, movimentos, despesas e contratos continuam válidos);
--   * sementes recriadas pela reaplicação (preços 'migracao', categorias padrão) vão para um schema de descarte,
--     nunca são apagadas;
--   * é repetível: rodar de novo não duplica (insere só o que falta);
--   * é reversível: o descarte guarda o que foi substituído, e o rollback pode ser rodado de novo.
-- Uso (postgres local): \i supabase/recuperacao/recuperar_arquivo.sql  e depois  select public.zunart_recuperar_arquivo();
-- =====================================================================
create or replace function public.zunart_copia_comum(origem text, destino text) returns int
language plpgsql as $$
declare cols text; n int;
begin
  select string_agg(quote_ident(c.column_name), ',' order by c.ordinal_position) into cols
    from information_schema.columns c
   where c.table_schema = split_part(destino,'.',1) and c.table_name = split_part(destino,'.',2)
     and exists (select 1 from information_schema.columns o where o.table_schema = split_part(origem,'.',1) and o.table_name = split_part(origem,'.',2) and o.column_name = c.column_name)
     and c.is_generated = 'NEVER' and c.identity_generation is null;
  execute format('insert into %s (%s) select %s from %s on conflict do nothing', destino, cols, cols, origem);
  get diagnostics n = row_count; return n;
end $$;

create or replace function public.zunart_recuperar_arquivo() returns jsonb
language plpgsql as $$
declare a17 text; a18 text; desc_ text := 'fin_recuperacao_descartados_'||to_char(clock_timestamp(),'YYYYMMDD_HH24MISS'); r jsonb := '{}'; n int; t text;
begin
  select nspname into a17 from pg_namespace where nspname like 'fin_arquivo_precos_%' order by nspname desc limit 1;
  select nspname into a18 from pg_namespace where nspname like 'fin_arquivo_2027_%' order by nspname desc limit 1;
  if a17 is null and a18 is null then return '{"recuperado":false,"motivo":"nenhum arquivo encontrado"}'; end if;
  execute format('create schema if not exists %I', desc_);

  if a17 is not null then
    -- tabela de preços: substitui as sementes da reaplicação pelo histórico original (ids preservados)
    if exists (select 1 from information_schema.tables where table_schema = a17 and table_name = 'fin_tabela_precos') then
      execute format('select count(*) from %I.fin_tabela_precos x where not exists (select 1 from public.fin_tabela_precos p where p::text = x::text)', a17) into n;
      if n > 0 then
        execute format('create table %I.fin_tabela_precos as select * from public.fin_tabela_precos', desc_);
        alter table public.fin_tabela_precos disable trigger fin_tabela_precos_imutavel;
        delete from public.fin_tabela_precos;
        execute format('insert into public.fin_tabela_precos select * from %I.fin_tabela_precos', a17);
        alter table public.fin_tabela_precos enable trigger fin_tabela_precos_imutavel;
        perform setval('public.fin_tabela_precos_id_seq', greatest((select max(id) from public.fin_tabela_precos), 1));
      end if;
      r := r || jsonb_build_object('fin_tabela_precos', n);
    end if;
    foreach t in array array['fin_irmaos','fin_irmaos_recusas'] loop
      if exists (select 1 from information_schema.tables where table_schema = a17 and table_name = t) then
        r := r || jsonb_build_object(t, public.zunart_copia_comum(a17||'.'||t, 'public.'||t));
      end if;
    end loop;
    if exists (select 1 from information_schema.tables where table_schema = a17 and table_name = 'contratos_precos') then
      execute format('update public.fin_contratos k set preco_origem = x.preco_origem, faixa = x.faixa, freq = x.freq, valor_sugerido_centavos = x.valor_sugerido_centavos,
                      preco_detalhe = x.preco_detalhe, ajuste_justificativa = x.ajuste_justificativa, irmao_aplicado = x.irmao_aplicado
                      from %I.contratos_precos x where x.id = k.id and (k.preco_origem, k.faixa, k.freq, k.valor_sugerido_centavos, k.irmao_aplicado)
                      is distinct from (x.preco_origem, x.faixa, x.freq, x.valor_sugerido_centavos, x.irmao_aplicado)', a17);
      get diagnostics n = row_count; r := r || jsonb_build_object('contratos', n);
    end if;
    if exists (select 1 from information_schema.tables where table_schema = a17 and table_name = 'cobrancas_idem') then
      execute format('update public.fin_cobrancas c set idem_chave = x.idem_chave from %I.cobrancas_idem x where x.id = c.id and c.idem_chave is null', a17);
      get diagnostics n = row_count; r := r || jsonb_build_object('chaves_taxas', n);
    end if;
    if exists (select 1 from information_schema.tables where table_schema = a17 and table_name = 'config') then
      execute format('insert into public.fin_config select * from %I.config on conflict (chave) do nothing', a17);
    end if;
  end if;

  if a18 is not null then
    -- categorias: as recriadas pela reaplicação vão para o descarte; voltam as originais com os mesmos ids
    if exists (select 1 from information_schema.tables where table_schema = a18 and table_name = 'fin_extra_categorias') then
      execute format('select count(*) from %I.fin_extra_categorias x where not exists (select 1 from public.fin_extra_categorias c where c.id = x.id and c.nome = x.nome)', a18) into n;
      if n > 0 and not exists (select 1 from public.fin_extras) then
        execute format('create table %I.fin_extra_categorias as select * from public.fin_extra_categorias', desc_);
        delete from public.fin_extra_categorias;
        execute format('insert into public.fin_extra_categorias select * from %I.fin_extra_categorias', a18);
        perform setval('public.fin_extra_categorias_id_seq', greatest((select max(id) from public.fin_extra_categorias), 1));
      end if;
    end if;
    foreach t in array array['fin_extras','fin_extra_parcelas','fin_extra_movs','fin_extra_despesas'] loop
      if exists (select 1 from information_schema.tables where table_schema = a18 and table_name = t) then
        if t = 'fin_extra_movs' then alter table public.fin_extra_movs disable trigger fin_extra_movs_imutavel; end if;
        r := r || jsonb_build_object(t, public.zunart_copia_comum(a18||'.'||t, 'public.'||t));
        if t = 'fin_extra_movs' then alter table public.fin_extra_movs enable trigger fin_extra_movs_imutavel; end if;
      end if;
    end loop;
  end if;
  return jsonb_build_object('recuperado', true, 'arquivo_precos', a17, 'arquivo_2027', a18, 'descarte', desc_, 'linhas', r);
end $$;
revoke all on function public.zunart_recuperar_arquivo() from public, anon, authenticated;
revoke all on function public.zunart_copia_comum(text,text) from public, anon, authenticated;
