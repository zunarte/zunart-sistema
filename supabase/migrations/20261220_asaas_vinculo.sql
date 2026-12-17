-- =====================================================================
-- Zunart · migração 2026-12-20 · ASAAS VINCULADO (sem cobrança automática por padrão)
-- Pré-requisitos: 20261216 … 20261219. Desfazer: supabase/rollback/20261220_asaas_vinculo.rollback.sql
--   * links de pagamento do Asaas por cobrança (Pix/boleto ou cartão com acréscimo), no máximo 1 ativo por cobrança;
--   * baixa automática pelo webhook já existente (fin_webhook_processar) + acréscimo do cartão lançado na cobrança;
--   * chaves em fin_config.integracao: ativo (webhook processa), emissao (botão "gerar link"), cobranca_auto (lote do mês);
--     TUDO desligado aqui. Liga em Ajustes depois que a chave de API e o token do webhook estiverem nos segredos da função.
--   * nenhuma chamada externa sai do banco; quem fala com o Asaas é a Edge Function asaas-cobrar (segredo ASAAS_API_KEY).
-- =====================================================================
begin;

create table if not exists public.fin_asaas_links (
  id uuid primary key default gen_random_uuid(),
  cobranca_id uuid not null references public.fin_cobrancas(id),
  forma text not null check (forma in ('pix_boleto','cartao')),
  asaas_payment_id text not null unique,
  link text not null,
  valor_centavos bigint not null check (valor_centavos > 0),
  vencimento date not null,
  status text not null default 'ativo' check (status in ('ativo','cancelado','pago')),
  ambiente text not null default 'sandbox' check (ambiente in ('sandbox','producao')),
  criado_em timestamptz not null default now(), criado_por text, atualizado_em timestamptz);
create unique index if not exists fin_asaas_links_um_ativo on public.fin_asaas_links (cobranca_id) where status = 'ativo';
alter table public.fin_asaas_links enable row level security;
revoke all on public.fin_asaas_links from anon, authenticated;

insert into public.fin_config (chave, valor) values
  ('integracao', '{"provedor":"asaas","ativo":false,"ambiente":"sandbox","emissao":false,"cobranca_auto":false}')
on conflict (chave) do update set valor = public.fin_config.valor
  || jsonb_build_object('emissao', coalesce(public.fin_config.valor->'emissao','false'::jsonb), 'cobranca_auto', coalesce(public.fin_config.valor->'cobranca_auto','false'::jsonb));

insert into public.fin_contas (nome, tipo) select 'Asaas', 'asaas' where not exists (select 1 from public.fin_contas where tipo = 'asaas');

-- --------------------------------------------------------------- configuração (admin lê/grava; serviço lê)
create or replace function public.fin_asaas_config() returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare c jsonb;
begin
  perform public.fin_exige_admin();
  select valor into c from public.fin_config where chave = 'integracao';
  return jsonb_build_object('ativo', coalesce((c->>'ativo')::boolean,false), 'emissao', coalesce((c->>'emissao')::boolean,false),
    'cobranca_auto', coalesce((c->>'cobranca_auto')::boolean,false), 'ambiente', coalesce(c->>'ambiente','sandbox'), 'email', public.meu_email(),
    'eventos_24h', (select count(*) from public.fin_int_eventos where provedor='asaas' and recebido_em > now() - interval '24 hours'),
    'ultimo_evento', (select max(recebido_em) from public.fin_int_eventos where provedor='asaas'),
    'links_ativos', (select count(*) from public.fin_asaas_links where status='ativo'));
end $$;

create or replace function public.fin_asaas_config_salvar(p jsonb) returns jsonb
language plpgsql security definer set search_path = public as $$
declare c jsonb; amb text;
begin
  perform public.fin_exige_admin();
  amb := coalesce(nullif(p->>'ambiente',''), 'sandbox');
  if amb not in ('sandbox','producao') then raise exception 'ZUNART_FIN_DADO_INVALIDO: ambiente'; end if;
  select valor into c from public.fin_config where chave = 'integracao' for update;
  if amb <> coalesce(c->>'ambiente','sandbox') and exists (select 1 from public.fin_asaas_links where status = 'ativo') then
    raise exception 'ZUNART_FIN_CONFLITO: há links ativos no ambiente atual; cancele-os antes de trocar de ambiente';
  end if;
  c := coalesce(c,'{}'::jsonb) || jsonb_build_object('provedor','asaas','ambiente',amb,
        'ativo', coalesce((p->>'ativo')::boolean, (c->>'ativo')::boolean, false),
        'emissao', coalesce((p->>'emissao')::boolean, (c->>'emissao')::boolean, false),
        'cobranca_auto', coalesce((p->>'cobranca_auto')::boolean, (c->>'cobranca_auto')::boolean, false));
  if (c->>'emissao')::boolean and not (c->>'ativo')::boolean then
    raise exception 'ZUNART_FIN_DADO_INVALIDO: ligue a baixa automática (webhook) antes de gerar links, senão o pagamento não dá baixa';
  end if;
  if (c->>'cobranca_auto')::boolean and not (c->>'emissao')::boolean then
    raise exception 'ZUNART_FIN_DADO_INVALIDO: a cobrança automática depende da geração de links ligada';
  end if;
  insert into public.fin_config (chave, valor) values ('integracao', c) on conflict (chave) do update set valor = excluded.valor, atualizado_em = now();
  perform public.fin_log('config','integracao','asaas', c, null);
  return public.fin_asaas_config();
end $$;

-- --------------------------------------------------------------- dados para a Edge Function (só serviço)
create or replace function public.fin_asaas_dados_cobranca_cfg() returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare c jsonb;
begin
  if not public.fin_sou_servico() then raise exception 'ZUNART_FIN_SO_SERVICO' using errcode = '42501'; end if;
  select valor into c from public.fin_config where chave = 'integracao';
  return jsonb_build_object('ativo', coalesce((c->>'ativo')::boolean,false), 'emissao', coalesce((c->>'emissao')::boolean,false),
    'cobranca_auto', coalesce((c->>'cobranca_auto')::boolean,false), 'ambiente', coalesce(c->>'ambiente','sandbox'));
end $$;

create or replace function public.fin_asaas_dados_cobranca(cid uuid) returns jsonb
language plpgsql stable security definer set search_path = public as $$
declare c record; r public.fin_responsaveis; al text; lk public.fin_asaas_links; cfg jsonb;
begin
  if not public.fin_sou_servico() then raise exception 'ZUNART_FIN_SO_SERVICO' using errcode = '42501'; end if;
  select * into c from public.fin_cobrancas_v where id = cid;
  if not found then raise exception 'ZUNART_FIN_NAO_ENCONTRADO: cobrança'; end if;
  select * into r from public.fin_responsaveis where id = c.responsavel_id;
  select dados->>'nome' into al from public.dados where tabela = 'alunos' and id = c.aluno_id;
  select * into lk from public.fin_asaas_links where cobranca_id = cid and status = 'ativo';
  select valor into cfg from public.fin_config where chave = 'integracao';
  return jsonb_build_object('id', c.id, 'tipo', c.tipo, 'competencia', c.competencia, 'vencimento', c.vencimento,
    'saldo_centavos', c.saldo_centavos, 'situacao', c.situacao, 'aluno', al,
    'descricao', coalesce(c.descricao, initcap(replace(c.tipo,'_',' ')) || coalesce(' ' || c.competencia,'')) || coalesce(' · ' || al, ''),
    'acrescimo_cartao', coalesce(public.fin_preco_item('acrescimo_cartao', public.fin_hoje()), 750),
    'hoje', public.fin_hoje(),
    'responsavel', case when r.id is null then null else jsonb_build_object('id', r.id, 'nome', r.nome, 'documento', r.documento,
                    'email', r.email, 'tel', r.tel, 'asaas_customer_id', r.asaas_customer_id) end,
    'link_ativo', case when lk.id is null then null else to_jsonb(lk) end,
    'config', jsonb_build_object('ativo', coalesce((cfg->>'ativo')::boolean,false), 'emissao', coalesce((cfg->>'emissao')::boolean,false),
                                 'cobranca_auto', coalesce((cfg->>'cobranca_auto')::boolean,false), 'ambiente', coalesce(cfg->>'ambiente','sandbox')));
end $$;

create or replace function public.fin_asaas_lote_mes(comp text) returns setof uuid
language sql stable security definer set search_path = public as $$
  select c.id from public.fin_cobrancas_v c join public.fin_responsaveis r on r.id = c.responsavel_id
   where public.fin_sou_servico() and c.competencia = comp and c.saldo_centavos > 0 and c.situacao not in ('cancelada','isenta')
     and coalesce(r.documento,'') <> ''
     and not exists (select 1 from public.fin_asaas_links l where l.cobranca_id = c.id and l.status in ('ativo','pago'))
   order by c.vencimento, c.id $$;

create or replace function public.fin_asaas_salvar_cliente(rid uuid, customer text) returns void
language plpgsql security definer set search_path = public as $$
begin
  if not public.fin_sou_servico() then raise exception 'ZUNART_FIN_SO_SERVICO' using errcode = '42501'; end if;
  update public.fin_responsaveis set asaas_customer_id = customer where id = rid and asaas_customer_id is distinct from customer;
end $$;

create or replace function public.fin_asaas_registrar_link(p jsonb) returns jsonb
language plpgsql security definer set search_path = public as $$
declare lk public.fin_asaas_links; cid uuid := (p->>'cobranca_id')::uuid;
begin
  if not public.fin_sou_servico() then raise exception 'ZUNART_FIN_SO_SERVICO' using errcode = '42501'; end if;
  perform 1 from public.fin_cobrancas where id = cid for update;
  select * into lk from public.fin_asaas_links where asaas_payment_id = p->>'asaas_payment_id';
  if found then return to_jsonb(lk); end if;   -- repetição (timeout) devolve o mesmo
  update public.fin_asaas_links set status = 'cancelado', atualizado_em = now() where cobranca_id = cid and status = 'ativo';
  insert into public.fin_asaas_links (cobranca_id, forma, asaas_payment_id, link, valor_centavos, vencimento, ambiente, criado_por)
  values (cid, p->>'forma', p->>'asaas_payment_id', p->>'link', (p->>'valor_centavos')::bigint, (p->>'vencimento')::date,
          coalesce(p->>'ambiente','sandbox'), p->>'criado_por')
  returning * into lk;
  perform public.fin_log('asaas_link','cobranca',cid::text, jsonb_build_object('forma',lk.forma,'valor',lk.valor_centavos,'payment',lk.asaas_payment_id), null);
  return to_jsonb(lk);
end $$;

create or replace function public.fin_asaas_marcar_cancelado(pid text) returns void
language plpgsql security definer set search_path = public as $$
begin
  if not public.fin_sou_servico() then raise exception 'ZUNART_FIN_SO_SERVICO' using errcode = '42501'; end if;
  update public.fin_asaas_links set status = 'cancelado', atualizado_em = now() where asaas_payment_id = pid and status = 'ativo';
end $$;

-- links para o app (admin)
create or replace function public.fin_asaas_links_ativos() returns setof public.fin_asaas_links
language plpgsql stable security definer set search_path = public as $$
begin
  perform public.fin_exige_admin();
  return query select * from public.fin_asaas_links where status = 'ativo' order by criado_em desc;
end $$;

-- --------------------------------------------------------------- webhook: acréscimo do cartão e status do link
create or replace function public.fin_webhook_processar(prov text, eid text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare ev public.fin_int_eventos; pay jsonb; cob public.fin_cobrancas; sit record; pid uuid; forma text; v bigint; liq bigint;
        st text := 'processado'; msg text; aloc bigint;
begin
  if not public.fin_sou_servico() then raise exception 'ZUNART_FIN_SO_SERVICO' using errcode = '42501'; end if;
  select * into ev from public.fin_int_eventos where provedor = prov and evento_id = eid for update;
  if ev.status in ('processado','ignorado') then return jsonb_build_object('status', ev.status); end if;
  update public.fin_int_eventos set tentativas = tentativas + 1 where provedor = prov and evento_id = eid;
  pay := ev.payload->'payment';
  if ev.tipo like 'PAYMENT_%' then
    select * into cob from public.fin_cobrancas
     where asaas_payment_id = pay->>'id' or id::text = pay->>'externalReference' order by (asaas_payment_id = pay->>'id') desc limit 1;
    if not found then
      insert into public.fin_alertas (tipo, detalhe) values ('sem_identificacao', ev.tipo||' de cobrança externa sem vínculo: '||coalesce(pay->>'id','?'));
      st := 'alerta';
    elsif cob.asaas_payment_id is null and pay->>'id' is not null and ev.tipo not in ('PAYMENT_CONFIRMED','PAYMENT_RECEIVED') then
      -- na confirmação o vínculo é gravado junto com o acréscimo do cartão (mais abaixo): a checagem adiada da cobrança
      -- precisa ver o valor final já com o acréscimo
      update public.fin_cobrancas set asaas_payment_id = pay->>'id' where id = cob.id;
    end if;
  end if;
  if st = 'processado' and ev.tipo in ('PAYMENT_CONFIRMED','PAYMENT_RECEIVED') then
    select id into pid from public.fin_pagamentos where asaas_payment_id = pay->>'id';
    if pid is not null then
      if ev.tipo = 'PAYMENT_RECEIVED' then
        update public.fin_pagamentos set disponivel_em = coalesce(nullif(pay->>'creditDate','')::date, nullif(pay->>'clientPaymentDate','')::date, public.fin_hoje())
         where id = pid and disponivel_em is null;
      end if;
      msg := 'confirmação repetida/atualizada: sem nova baixa';
    else
      perform 1 from public.fin_cobrancas where id = cob.id for update;
      select * into sit from public.fin_cobrancas_v where id = cob.id;
      v := round((pay->>'value')::numeric * 100)::bigint;
      /* cartão pelo Asaas: o link sai com o acréscimo do cartão (pago pelo responsável). Lança o acréscimo na cobrança
         antes de alocar, igual à baixa manual no cartão — não vira crédito nem alerta. */
      if pay->>'billingType' = 'CREDIT_CARD' and sit.saldo_centavos > 0 and sit.situacao not in ('cancelada','isenta')
         and v - sit.saldo_centavos = coalesce(public.fin_preco_item('acrescimo_cartao', public.fin_hoje()), 750) then
        update public.fin_cobrancas set acrescimo_centavos = acrescimo_centavos + (v - sit.saldo_centavos) where id = cob.id;
        perform public.fin_log('acrescimo','cobranca',cob.id::text,jsonb_build_object('valor',v - sit.saldo_centavos), 'Taxa do cartão paga pelo responsável (Asaas)');
        select * into sit from public.fin_cobrancas_v where id = cob.id;
      end if;
      update public.fin_cobrancas set asaas_payment_id = pay->>'id' where id = cob.id and asaas_payment_id is null and pay->>'id' is not null;
      liq := coalesce(round((pay->>'netValue')::numeric * 100)::bigint, v);
      forma := case when pay->>'pixAutomaticAuthorization' is not null then 'asaas_pix_automatico'
                    when pay->>'billingType' = 'PIX' then 'asaas_pix'
                    when pay->>'billingType' = 'CREDIT_CARD' then 'asaas_cartao_recorrente'
                    when pay->>'billingType' = 'BOLETO' then 'boleto' else 'asaas_pix' end;
      insert into public.fin_pagamentos (responsavel_id, data_pagamento, forma, valor_bruto_centavos, taxa_centavos, conta_id,
             disponivel_previsto, disponivel_em, origem, idem_chave, asaas_payment_id, conciliacao, obs)
      values (cob.responsavel_id, coalesce(nullif(pay->>'clientPaymentDate','')::date, nullif(pay->>'paymentDate','')::date, public.fin_hoje()),
              forma, v, greatest(v - liq, 0), (select id from public.fin_contas where tipo = 'asaas' and ativa order by criado_em limit 1),
              nullif(pay->>'estimatedCreditDate','')::date,
              case when ev.tipo = 'PAYMENT_RECEIVED' then coalesce(nullif(pay->>'creditDate','')::date, public.fin_hoje()) end,
              'asaas', 'asaas:'||(pay->>'id'), pay->>'id', 'pendente', 'Asaas '||ev.tipo)
      returning id into pid;
      aloc := least(v, greatest(sit.saldo_centavos,0));
      if sit.situacao in ('cancelada','isenta') then aloc := 0; end if;
      if aloc > 0 then
        insert into public.fin_alocacoes (pagamento_id, cobranca_id, valor_centavos, criado_por) values (pid, cob.id, aloc, 'asaas');
      end if;
      if aloc < v then
        -- pagamento manual já quitou (ou quitou parte): NÃO duplica baixa; vira crédito e alerta para conferência
        insert into public.fin_alertas (tipo, cobranca_id, pagamento_id, detalhe)
        values (case when sit.recebido_centavos > 0 then 'duplicidade' else 'divergencia' end, cob.id, pid,
                format('Asaas confirmou %s, cobrança tinha saldo %s (recebido antes: %s). Sobra ficou como crédito para conferência.',
                       v, sit.saldo_centavos, sit.recebido_centavos));
        st := 'alerta';
      end if;
      if v <> sit.valor_final_centavos and sit.recebido_centavos = 0 then
        insert into public.fin_alertas (tipo, cobranca_id, pagamento_id, detalhe)
        values ('divergencia', cob.id, pid, format('valor esperado %s, recebido %s', sit.valor_final_centavos, v));
        st := 'alerta';
      end if;
    end if;
  elsif st = 'processado' and ev.tipo = 'PAYMENT_REFUNDED' then
    select id into pid from public.fin_pagamentos where asaas_payment_id = pay->>'id';
    if pid is null then
      insert into public.fin_alertas (tipo, cobranca_id, detalhe) values ('fora_de_ordem', cob.id, 'estorno recebido antes da confirmação: '||(pay->>'id'));
      update public.fin_int_eventos set status = 'pendente', erro = 'aguardando confirmação' where provedor = prov and evento_id = eid;
      return jsonb_build_object('status','pendente');
    end if;
    select valor_bruto_centavos - estornado_centavos into v from public.fin_pagamentos_v where id = pid;
    if v > 0 then perform public.fin_estornar(pid, v, 'Asaas: '||ev.tipo, 'asaas-estorno:'||eid, public.fin_hoje(), 'asaas'); end if;
  elsif st = 'processado' and ev.tipo in ('PAYMENT_PARTIALLY_REFUNDED','PAYMENT_CHARGEBACK_REQUESTED','PAYMENT_CHARGEBACK_DISPUTE',
                                         'PAYMENT_RECEIVED_IN_CASH_UNDONE','PAYMENT_DELETED','PAYMENT_REPROVED_BY_RISK_ANALYSIS',
                                         'PAYMENT_CREDIT_CARD_CAPTURE_REFUSED') then
    insert into public.fin_alertas (tipo, cobranca_id, detalhe)
    values (case when ev.tipo like '%CHARGEBACK%' then 'chargeback' when ev.tipo = 'PAYMENT_PARTIALLY_REFUNDED' then 'estorno_parcial' else 'integracao' end,
            cob.id, ev.tipo||' em '||coalesce(pay->>'id','?')||': conferir e registrar manualmente');
    st := 'alerta';
  elsif st = 'processado' and ev.tipo in ('PAYMENT_CREATED','PAYMENT_UPDATED','PAYMENT_OVERDUE','PAYMENT_RESTORED') then
    -- informativo; chegando depois da confirmação não muda nada (fora de ordem tratado por não regredir estado)
    msg := 'informativo';
  elsif ev.tipo like 'SUBSCRIPTION_%' or ev.tipo like 'PIX_AUTOMATIC_RECURRING_%' then
    insert into public.fin_int_sync (provedor, entidade, entidade_id, ext_id, estado, idem_chave)
    values (prov, case when ev.tipo like 'SUBSCRIPTION_%' then 'assinatura' else 'autorizacao_pix' end,
            coalesce(ev.recurso_id,'?'), ev.recurso_id, ev.tipo, prov||':'||coalesce(ev.recurso_id,'?'))
    on conflict (provedor, entidade, entidade_id) do update set estado = excluded.estado, atualizado_em = now();
    if ev.tipo in ('SUBSCRIPTION_INACTIVATED','SUBSCRIPTION_DELETED','PIX_AUTOMATIC_RECURRING_AUTHORIZATION_CANCELLED',
                   'PIX_AUTOMATIC_RECURRING_AUTHORIZATION_EXPIRED','PIX_AUTOMATIC_RECURRING_AUTHORIZATION_REFUSED') then
      insert into public.fin_alertas (tipo, detalhe) values ('integracao', ev.tipo||' '||coalesce(ev.recurso_id,'')||': próximas cobranças não serão automáticas');
      st := 'alerta';
    end if;
  elsif st = 'processado' then
    st := 'ignorado'; msg := 'evento sem tratamento nesta etapa';
  end if;
  if ev.tipo in ('PAYMENT_CONFIRMED','PAYMENT_RECEIVED') then
    update public.fin_asaas_links set status = 'pago', atualizado_em = now() where asaas_payment_id = pay->>'id' and status = 'ativo';
  elsif ev.tipo in ('PAYMENT_DELETED','PAYMENT_REFUNDED') then
    update public.fin_asaas_links set status = 'cancelado', atualizado_em = now() where asaas_payment_id = pay->>'id' and status = 'ativo';
  end if;
  update public.fin_int_eventos set status = st, erro = msg, processado_em = now() where provedor = prov and evento_id = eid;
  -- eventos de estorno que aguardavam a confirmação: tenta de novo
  if ev.tipo in ('PAYMENT_CONFIRMED','PAYMENT_RECEIVED') then
    perform public.fin_webhook_processar(prov, e.evento_id) from public.fin_int_eventos e
      where e.provedor = prov and e.status = 'pendente' and e.recurso_id = ev.recurso_id and e.evento_id <> eid;
  end if;
  return jsonb_build_object('status', st);
end $$;

-- --------------------------------------------------------------- permissões
do $$
declare f record;
begin
  for f in select p.oid::regprocedure sig, p.proname from pg_proc p where p.pronamespace = 'public'::regnamespace
             and p.proname in ('fin_asaas_config','fin_asaas_config_salvar','fin_asaas_links_ativos','fin_asaas_dados_cobranca',
                               'fin_asaas_lote_mes','fin_asaas_dados_cobranca_cfg','fin_asaas_salvar_cliente','fin_asaas_registrar_link','fin_asaas_marcar_cancelado') loop
    execute format('revoke all on function %s from public, anon', f.sig);
    if f.proname in ('fin_asaas_config','fin_asaas_config_salvar','fin_asaas_links_ativos') then
      execute format('grant execute on function %s to authenticated', f.sig);
    else
      execute format('revoke all on function %s from authenticated', f.sig);
      execute format('grant execute on function %s to service_role', f.sig);
    end if;
  end loop;
end $$;
grant select, insert, update on public.fin_asaas_links to service_role;

commit;
