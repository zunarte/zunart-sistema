-- Desfaz 20261220_asaas_vinculo (não apaga dados: links vão para fin_arquivo_asaas_<ts>; config volta a tudo desligado)
begin;
do $$
declare s text := 'fin_arquivo_asaas_' || to_char(clock_timestamp(),'YYYYMMDD_HH24MISS_MS');
begin
  if to_regclass('public.fin_asaas_links') is not null then
    execute format('create schema %I', s);
    execute format('create table %I.fin_asaas_links as select * from public.fin_asaas_links', s);
  end if;
end $$;
update public.fin_config set valor = valor - 'emissao' - 'cobranca_auto' || '{"ativo":false}' where chave = 'integracao';
drop function if exists public.fin_asaas_config(), public.fin_asaas_config_salvar(jsonb), public.fin_asaas_links_ativos(),
  public.fin_asaas_dados_cobranca(uuid), public.fin_asaas_dados_cobranca_cfg(), public.fin_asaas_lote_mes(text), public.fin_asaas_salvar_cliente(uuid,text),
  public.fin_asaas_registrar_link(jsonb), public.fin_asaas_marcar_cancelado(text);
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
    elsif cob.asaas_payment_id is null and pay->>'id' is not null then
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
  update public.fin_int_eventos set status = st, erro = msg, processado_em = now() where provedor = prov and evento_id = eid;
  -- eventos de estorno que aguardavam a confirmação: tenta de novo
  if ev.tipo in ('PAYMENT_CONFIRMED','PAYMENT_RECEIVED') then
    perform public.fin_webhook_processar(prov, e.evento_id) from public.fin_int_eventos e
      where e.provedor = prov and e.status = 'pendente' and e.recurso_id = ev.recurso_id and e.evento_id <> eid;
  end if;
  return jsonb_build_object('status', st);
end $$;
drop table if exists public.fin_asaas_links;
commit;
