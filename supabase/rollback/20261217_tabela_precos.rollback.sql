-- =====================================================================
-- Zunart · DESFAZ a migração 20261217 (tabela de preços e regras comerciais)
-- Nada é perdido: tabela de preços, vínculos de irmãos, recusas, colunas novas dos contratos,
-- chave de idempotência das taxas e as configs novas vão para o schema fin_arquivo_precos_<data-hora>.
-- Cobranças e pagamentos criados continuam onde estão (fin_cobrancas/fin_pagamentos).
-- fin_tabela_imutavel() fica: protege o histórico arquivado.
-- =====================================================================
begin;
do $$
declare s text := 'fin_arquivo_precos_' || to_char(clock_timestamp(),'YYYYMMDD_HH24MISS_MS');
begin
  execute format('create schema %I', s);
  execute format('alter table public.fin_tabela_precos set schema %I', s);
  execute format('alter table public.fin_irmaos set schema %I', s);
  execute format('alter table public.fin_irmaos_recusas set schema %I', s);
  execute format('create table %I.contratos_precos as select id, aluno_id, preco_origem, faixa, freq, valor_sugerido_centavos, preco_detalhe, ajuste_justificativa, irmao_aplicado from public.fin_contratos', s);
  execute format('create table %I.cobrancas_idem as select id, idem_chave from public.fin_cobrancas where idem_chave is not null', s);
  execute format('create table %I.config as select * from public.fin_config where chave in (''regra_irmaos'',''acrescimo_cartao'')', s);
  execute format('revoke all on all tables in schema %I from public, anon, authenticated', s);
end $$;
delete from public.fin_config where chave in ('regra_irmaos','acrescimo_cartao');

drop view if exists public.fin_cobrancas_v;
drop index if exists public.fin_cobrancas_idem_uniq;
alter table public.fin_cobrancas drop column if exists idem_chave;

create view public.fin_cobrancas_v with (security_invoker = true) as
select c.*,
  coalesce(a.recebido, 0) as recebido_centavos,
  case when c.cancelada_em is not null or c.isenta then 0 else c.valor_final_centavos - coalesce(a.recebido,0) end as saldo_centavos,
  case
    when c.cancelada_em is not null then 'cancelada'
    when c.isenta then 'isenta'
    when coalesce(a.recebido,0) >= c.valor_final_centavos then 'paga'
    when coalesce(a.recebido,0) > 0 then 'parcial'
    when c.competencia > public.fin_comp_de(public.fin_hoje()) then 'prevista'
    else 'aberta' end as situacao,
  (c.cancelada_em is null and not c.isenta and coalesce(a.recebido,0) < c.valor_final_centavos
     and c.vencimento < public.fin_hoje()) as vencida,
  case when c.cancelada_em is null and not c.isenta and coalesce(a.recebido,0) < c.valor_final_centavos
       and c.vencimento < public.fin_hoje() then public.fin_hoje() - c.vencimento else 0 end as dias_atraso,
  (select max(m.quando) from public.fin_mensagens m where m.cobranca_id = c.id and m.estado = 'envio_confirmado') as ultima_cobranca_em,
  (select m.estado from public.fin_mensagens m where m.cobranca_id = c.id order by m.quando desc, m.id desc limit 1) as ultima_msg_estado
from public.fin_cobrancas c
left join (select cobranca_id, sum(valor_centavos) recebido from public.fin_alocacoes group by cobranca_id) a on a.cobranca_id = c.id;
grant select on public.fin_cobrancas_v to authenticated;
revoke all on public.fin_cobrancas_v from anon;

alter table public.fin_contratos drop column if exists preco_origem, drop column if exists faixa, drop column if exists freq,
  drop column if exists valor_sugerido_centavos, drop column if exists preco_detalhe, drop column if exists ajuste_justificativa,
  drop column if exists irmao_aplicado;

drop function if exists public.fin_calcular_preco(jsonb), public.fin_salvar_preco(text,bigint,date,text,bigint,text), public.fin_tabela_atual(),
  public.fin_cobrar_taxa(text,text,text,boolean,text), public.fin_aplicar_tabela(text[],text,boolean), public.fin_pendencias_preco(),
  public.fin_regra_irmao(bigint,int,int,int,bigint,bigint), public.fin_preco_item(text,date), public.fin_idade(date,date),
  public.fin_faixa(int), public.fin_data_ok(text),
  public.zunart_irmaos(), public.zunart_vincular_irmaos(text,text), public.zunart_desvincular_irmao(text),
  public.zunart_recusar_irmaos(text,text), public.zunart_sugerir_irmaos(text,text), public.zunart_aluno_ativo(text), public.zunart_tel_norm(text);

-- versões da 20261216
create or replace function public.fin_definir_contrato(p jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare aid text := p->>'aluno_id'; ini text := p->>'inicio'; atual public.fin_contratos; cid uuid;
begin
  perform public.fin_exige_admin();
  if coalesce(aid,'') = '' or not public.fin_comp_ok(coalesce(ini,'')) then raise exception 'ZUNART_FIN_DADO_INVALIDO: aluno e competência de início'; end if;
  if not exists (select 1 from public.dados where tabela='alunos' and id = aid) then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: aluno %', aid; end if;
  perform pg_advisory_xact_lock(hashtext('fin_contrato:'||aid));
  select * into atual from public.fin_contratos where aluno_id = aid and fim is null;
  if found then
    if atual.inicio >= ini then
      -- mesma competência de início: corrige o contrato aberto (antes de qualquer cobrança gerada nele)
      if exists (select 1 from public.fin_cobrancas where contrato_id = atual.id) then
        raise exception 'ZUNART_FIN_CONTRATO_COM_COBRANCAS: o contrato atual já gerou cobranças; a mudança precisa valer a partir de um mês depois de %', atual.inicio;
      end if;
      update public.fin_contratos set responsavel_id = (p->>'responsavel_id')::uuid, plano_id = (p->>'plano_id')::uuid,
        valor_negociado_centavos = nullif(p->>'valor_negociado_centavos','')::bigint,
        desconto_fixo_centavos = coalesce(nullif(p->>'desconto_fixo_centavos','')::bigint,0),
        desconto_pct = coalesce(nullif(p->>'desconto_pct','')::numeric,0),
        dia_venc = (p->>'dia_venc')::smallint, inicio = ini,
        meses_cobranca = case when jsonb_typeof(p->'meses_cobranca') = 'array' then array(select jsonb_array_elements_text(p->'meses_cobranca')::smallint) end,
        obs = nullif(p->>'obs',''), revisar = false, revisar_motivo = null
       where id = atual.id;
      perform public.fin_log('corrigir','contrato',atual.id::text,p, nullif(p->>'justificativa',''));
      return atual.id;
    end if;
    update public.fin_contratos set fim = public.fin_comp_add(ini,-1), motivo_fim = coalesce(nullif(p->>'justificativa',''),'alteração de plano/valor')
     where id = atual.id;
  end if;
  insert into public.fin_contratos (aluno_id, responsavel_id, plano_id, valor_negociado_centavos, desconto_fixo_centavos, desconto_pct,
                                    dia_venc, inicio, meses_cobranca, obs, criado_por)
  values (aid, (p->>'responsavel_id')::uuid, (p->>'plano_id')::uuid, nullif(p->>'valor_negociado_centavos','')::bigint,
          coalesce(nullif(p->>'desconto_fixo_centavos','')::bigint,0), coalesce(nullif(p->>'desconto_pct','')::numeric,0),
          (p->>'dia_venc')::smallint, ini,
          case when jsonb_typeof(p->'meses_cobranca') = 'array' then array(select jsonb_array_elements_text(p->'meses_cobranca')::smallint) end,
          nullif(p->>'obs',''), public.meu_email())
  returning id into cid;
  perform public.fin_log(case when atual.id is null then 'criar' else 'alterar' end,'contrato',cid::text,p, nullif(p->>'justificativa',''));
  return cid;
end $$;

create or replace function public.fin_previa_mes(comp text) returns table (
  aluno_id text, contrato_id uuid, responsavel_id uuid, plano text, vencimento date,
  valor_original_centavos bigint, desconto_centavos bigint, valor_final_centavos bigint,
  isenta boolean, permuta boolean, acao text, motivo text)
language plpgsql stable security definer set search_path = public as $$
declare irm jsonb;
begin
  perform public.fin_exige_admin();
  if not public.fin_comp_ok(coalesce(comp,'')) then raise exception 'ZUNART_FIN_DADO_INVALIDO: competência'; end if;
  select valor into irm from public.fin_config where chave = 'desconto_irmaos';
  return query
  with base as (
    select k.*, pl.tipo as ptipo, pl.nome as pnome,
           coalesce(k.valor_negociado_centavos, public.fin_preco_plano(k.plano_id, comp)) as preco,
           exists (select 1 from public.fin_pausas z where z.contrato_id = k.id and z.de <= comp and coalesce(z.ate,'9999-12') >= comp) as pausado,
           exists (select 1 from public.fin_cobrancas c where c.aluno_id = k.aluno_id and c.competencia = comp
                     and c.tipo = 'mensalidade' and c.cancelada_em is null) as ja,
           exists (select 1 from public.dados d where d.tabela='alunos' and d.id = k.aluno_id) as existe
      from public.fin_contratos k join public.fin_planos pl on pl.id = k.plano_id
     where k.inicio <= comp and coalesce(k.fim,'9999-12') >= comp
  ), ordem as (
    select b.*, row_number() over (partition by b.responsavel_id order by b.preco desc nulls last, b.aluno_id) as n_irmao,
           count(*) over (partition by b.responsavel_id) as qtd_irmaos
      from base b where not b.pausado and not b.ja and b.existe
  ), calc as (
    select o.*,
      case when o.ptipo in ('bolsa_integral','isencao') then 0 else coalesce(o.preco,0) end as orig,
      case when o.ptipo in ('bolsa_integral','isencao') then 0 else
        least(coalesce(o.preco,0),
          o.desconto_fixo_centavos
          + round(coalesce(o.preco,0) * o.desconto_pct / 100.0)::bigint
          + case when coalesce((irm->>'ativo')::boolean,false) and o.n_irmao >= coalesce((irm->>'a_partir_do')::int,2)
                 then case when irm->>'tipo' = 'fixo' then coalesce((irm->>'valor')::bigint,0)
                           else round(coalesce(o.preco,0) * coalesce((irm->>'valor')::numeric,0) / 100.0)::bigint end
                 else 0 end) end as desc_
      from ordem o
  )
  select c.aluno_id, c.id, c.responsavel_id, c.pnome, public.fin_venc(comp, c.dia_venc),
         c.orig, c.desc_, c.orig - c.desc_, c.ptipo in ('bolsa_integral','isencao') or (c.orig - c.desc_) = 0,
         c.ptipo = 'permuta',
         case when c.preco is null and c.ptipo not in ('bolsa_integral','isencao') then 'pular' else 'gerar' end,
         case when c.preco is null and c.ptipo not in ('bolsa_integral','isencao') then 'plano sem preço vigente nesta competência'
              when c.meses_cobranca is not null and not (split_part(comp,'-',2)::smallint = any (c.meses_cobranca)) then 'mês fora dos meses de cobrança do contrato'
              else null end
    from calc c
   where c.meses_cobranca is null or split_part(comp,'-',2)::smallint = any (c.meses_cobranca)
  union all
  select b.aluno_id, b.id, b.responsavel_id, b.pnome, null::date, null::bigint, null::bigint, null::bigint, null::boolean, null::boolean,
         'pular', case when b.ja then 'já existe mensalidade desta competência' when b.pausado then 'contrato suspenso/trancado'
                       when not b.existe then 'aluno não existe mais no cadastro' end
    from base b where b.ja or b.pausado or not b.existe
  union all
  select b.aluno_id, b.id, b.responsavel_id, b.pnome, null::date, null, null, null, null, null, 'pular', 'mês fora dos meses de cobrança do contrato'
    from base b where not b.ja and not b.pausado and b.existe and b.meses_cobranca is not null
     and not (split_part(comp,'-',2)::smallint = any (b.meses_cobranca));
end $$;

create or replace function public.fin_salvar_config(k text, v jsonb) returns void
language plpgsql security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  if k not in ('desconto_irmaos','lembretes','taxas') then raise exception 'ZUNART_FIN_DADO_INVALIDO: configuração % não é editável pelo app', k; end if;
  insert into public.fin_config (chave, valor) values (k, v) on conflict (chave) do update set valor = excluded.valor, atualizado_em = now();
  perform public.fin_log('config','config',k,v);
end $$;

create or replace function public.zunart_config_restrita(t text, i text) returns boolean
language sql immutable as $$ select t = 'config' and i in ('valorPadrao','pix') $$;
commit;
