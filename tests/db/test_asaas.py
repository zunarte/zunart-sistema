"""Asaas vinculado (migração 20261220): links por cobrança, configuração, webhook com acréscimo do cartão, lote do mês,
permissões e rollback. Postgres LOCAL, dados fictícios, nenhuma chamada externa (quem chamaria o Asaas é a Edge Function).
Uso: PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_asaas.py
"""
import os, sys, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_auditoria as A

A.DB = 'zunart_asaas'
_conn = A.conn
A.conn = lambda db=A.DB, auto=False: _conn(db, auto)           # banco próprio (não mexe no da auditoria)
_q = A.q
A.q = lambda sql, args=(), db=A.DB: _q(sql, args, db)
A.q1 = lambda sql, args=(), db=A.DB: (lambda r: r[0][0] if r else None)(A.q(sql, args, db))
M20 = os.path.join(A.SB, 'migrations', '20261220_asaas_vinculo.sql')
RB20 = os.path.join(A.SB, 'rollback', '20261220_asaas_vinculo.rollback.sql')
A.MIG.append(M20)
ok, q, q1, tenta, erro, J, ADMIN, EQUIPE = A.ok, A.q, A.q1, A.tenta, A.erro, A.J, A.ADMIN, A.EQUIPE

def evento(tipo, pid, cid, valor, forma='BOLETO', liquido=None):
    return J({'id': 'evt_' + uuid.uuid4().hex[:10], 'event': tipo, 'payment': {'id': pid, 'externalReference': str(cid), 'value': valor,
             'netValue': liquido if liquido is not None else valor, 'billingType': forma, 'clientPaymentDate': '2027-02-05', 'creditDate': '2027-02-06'}})

def main():
    A.cria(A.DB)
    # fixture: responsável com CPF, cobrança de R$ 149,00
    rid = A.um(ADMIN, "select public.fin_salvar_responsavel(%s::jsonb)", (J({'nome': 'Mãe Fictícia', 'documento': '123.456.789-09', 'tel': '(35) 99999-0000'}),))
    c1 = A.um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'mensalidade', 'responsavel_id': str(rid), 'competencia': '2027-02', 'vencimento': '2027-02-10', 'valor_original_centavos': 14900}),))
    c2 = A.um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'mensalidade', 'responsavel_id': str(rid), 'competencia': '2027-02', 'vencimento': '2027-02-10', 'valor_original_centavos': 9900}),))

    cfg = tenta(ADMIN, 'select public.fin_asaas_config()')
    ok('config: tudo DESLIGADO por padrão (webhook, links e cobrança automática)', isinstance(cfg, dict) and not cfg['ativo'] and not cfg['emissao'] and not cfg['cobranca_auto'] and cfg['ambiente'] == 'sandbox', cfg)
    ok('config: equipe não lê nem grava', A.erro(tenta(EQUIPE, 'select public.fin_asaas_config()'), 'SEM_PERMISSAO') and A.erro(tenta(EQUIPE, "select public.fin_asaas_config_salvar('{\"ativo\":true}')"), 'SEM_PERMISSAO'))
    r = tenta(ADMIN, "select public.fin_asaas_config_salvar('{\"emissao\":true}')")
    ok('config: ligar links sem ligar a baixa automática é recusado', A.erro(r, 'baixa automática'), r)
    r = tenta(ADMIN, "select public.fin_asaas_config_salvar('{\"ativo\":true,\"cobranca_auto\":true}')")
    ok('config: cobrança automática sem links ligados é recusada', A.erro(r, 'depende da geração'), r)
    cfg = tenta(ADMIN, "select public.fin_asaas_config_salvar('{\"ativo\":true,\"emissao\":true}')")
    ok('config: admin liga webhook + links (cobrança automática continua desligada)', cfg['ativo'] and cfg['emissao'] and not cfg['cobranca_auto'], cfg)

    for fn, args in (('fin_asaas_dados_cobranca', f"'{c1}'::uuid"), ('fin_asaas_registrar_link', "'{}'::jsonb"), ('fin_asaas_lote_mes', "'2027-02'"),
                     ('fin_asaas_salvar_cliente', f"'{rid}'::uuid,'x'"), ('fin_asaas_dados_cobranca_cfg', '')):
        r = tenta(ADMIN, f'select public.{fn}({args})')
        ok(f'serviço: {fn} negado até para admin pela API (só a Edge Function)', isinstance(r, tuple) and r[0] == 'erro', r)

    d = q1('select public.fin_asaas_dados_cobranca(%s)', (c1,))
    ok('dados para o link: saldo, CPF do responsável, acréscimo do cartão vigente (R$ 7,50)', d['saldo_centavos'] == 14900 and d['responsavel']['documento'] == '123.456.789-09' and d['acrescimo_cartao'] == 750 and d['link_ativo'] is None, d)
    L = lambda pid, forma='pix_boleto', v=14900: q1('select public.fin_asaas_registrar_link(%s::jsonb)', (J({'cobranca_id': str(c1), 'forma': forma, 'asaas_payment_id': pid, 'link': 'https://sandbox.asaas.com/i/' + pid, 'valor_centavos': v, 'vencimento': '2027-02-10', 'ambiente': 'sandbox'}),))
    a1 = L('pay_1'); a1b = L('pay_1')
    ok('registrar link repetido (timeout) devolve o mesmo', a1['id'] == a1b['id'] and q1("select count(*) from fin_asaas_links") == 1)
    L('pay_2', 'cartao', 15650)
    ok('novo link (cartão) cancela o anterior: 1 ativo por cobrança', q("select asaas_payment_id, status from fin_asaas_links order by criado_em") == [('pay_1', 'cancelado'), ('pay_2', 'ativo')])
    links = tenta(ADMIN, 'select count(*) from public.fin_asaas_links_ativos()')
    ok('app (admin) lista links ativos; equipe não', links == 1 and A.erro(tenta(EQUIPE, 'select count(*) from public.fin_asaas_links_ativos()'), 'SEM_PERMISSAO'), links)
    ok('tabela de links fechada para a API (RLS, sem grant)', isinstance(tenta(ADMIN, 'select count(*) from public.fin_asaas_links'), tuple))

    # webhook: pagou no cartão com a taxa → acréscimo lançado, cobrança quitada, sem crédito/alerta, link pago
    r = q1("select public.fin_webhook_registrar('asaas', %s::jsonb)", (evento('PAYMENT_RECEIVED', 'pay_2', c1, 156.5, 'CREDIT_CARD', 151.0),))
    s = q("select situacao, acrescimo_centavos, saldo_centavos, recebido_centavos from fin_cobrancas_v where id=%s", (c1,))[0]
    ok('webhook cartão R$ 156,50: acréscimo R$ 7,50 lançado na cobrança e quitada (saldo 0)', r['status'] == 'processado' and s[1] == 750 and s[2] == 0 and s[3] == 15650, (r, s))
    ok('webhook cartão: sem alerta de divergência nem crédito sobrando', q1("select count(*) from fin_alertas where cobranca_id=%s", (c1,)) == 0)
    ok('webhook: link marcado como pago', q1("select status from fin_asaas_links where asaas_payment_id='pay_2'") == 'pago')
    ok('webhook: taxa do Asaas (156,50 − 151,00) registrada no pagamento', q1("select taxa_centavos from fin_pagamentos where asaas_payment_id='pay_2'") == 550)
    ev2 = evento('PAYMENT_RECEIVED', 'pay_2', c1, 156.5, 'CREDIT_CARD', 151.0)
    q1("select public.fin_webhook_registrar('asaas', %s::jsonb)", (ev2,))
    ok('webhook repetido (outro id de evento, mesmo pagamento): sem segunda baixa', q1("select count(*) from fin_pagamentos where asaas_payment_id='pay_2'") == 1 and q1("select acrescimo_centavos from fin_cobrancas where id=%s", (c1,)) == 750)
    # Pix/boleto valor exato
    q1('select public.fin_asaas_registrar_link(%s::jsonb)', (J({'cobranca_id': str(c2), 'forma': 'pix_boleto', 'asaas_payment_id': 'pay_3', 'link': 'https://x/3', 'valor_centavos': 9900, 'vencimento': '2027-02-10'}),))
    q1("select public.fin_webhook_registrar('asaas', %s::jsonb)", (evento('PAYMENT_RECEIVED', 'pay_3', c2, 99.0, 'PIX', 98.01),))
    ok('webhook Pix R$ 99,00: quitada sem acréscimo', q("select saldo_centavos, acrescimo_centavos from fin_cobrancas_v where id=%s", (c2,))[0] == (0, 0))
    # cartão com valor que NÃO é saldo + taxa → não inventa acréscimo; vira alerta
    c3 = A.um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'mensalidade', 'responsavel_id': str(rid), 'competencia': '2027-03', 'vencimento': '2027-03-10', 'valor_original_centavos': 14900}),))
    q1("select public.fin_webhook_registrar('asaas', %s::jsonb)", (evento('PAYMENT_RECEIVED', 'pay_4', c3, 160.0, 'CREDIT_CARD'),))
    ok('cartão com valor diferente de saldo + taxa: não lança acréscimo, gera alerta para conferir', q1("select acrescimo_centavos from fin_cobrancas where id=%s", (c3,)) == 0 and q1("select count(*) from fin_alertas where cobranca_id=%s", (c3,)) >= 1)
    # lote do mês
    c4 = A.um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'mensalidade', 'responsavel_id': str(rid), 'competencia': '2027-04', 'vencimento': '2027-04-10', 'valor_original_centavos': 14900}),))
    rsc = A.um(ADMIN, "select public.fin_salvar_responsavel(%s::jsonb)", (J({'nome': 'Pai Sem CPF'}),))
    A.um(ADMIN, "select public.fin_criar_cobranca(%s::jsonb)", (J({'tipo': 'mensalidade', 'responsavel_id': str(rsc), 'competencia': '2027-04', 'vencimento': '2027-04-10', 'valor_original_centavos': 9900}),))
    ok('lote do mês: só cobranças com saldo, sem link e com CPF', [str(x[0]) for x in q("select public.fin_asaas_lote_mes('2027-04')")] == [str(c4)])
    # ambiente
    q1('select public.fin_asaas_registrar_link(%s::jsonb)', (J({'cobranca_id': str(c4), 'forma': 'pix_boleto', 'asaas_payment_id': 'pay_5', 'link': 'https://x/5', 'valor_centavos': 14900, 'vencimento': '2027-04-10'}),))
    r = tenta(ADMIN, "select public.fin_asaas_config_salvar('{\"ambiente\":\"producao\"}')")
    ok('trocar sandbox → produção com link ativo é recusado (link de teste não vira cobrança real)', A.erro(r, 'links ativos'), r)
    # rollback e reaplicação
    antes = q1("select count(*) from fin_asaas_links")
    with A.conn(auto=True) as c: A.arq(c, RB20)
    ok('rollback: tabela de links arquivada (não apagada) e config sem emissão', q1("select to_regclass('public.fin_asaas_links')") is None and q1("select count(*) from pg_namespace where nspname like 'fin_arquivo_asaas_%%'") == 1
       and q1("select valor ? 'emissao' from fin_config where chave='integracao'") is False and q1("select (valor->>'ativo')::boolean from fin_config where chave='integracao'") is False)
    r = q1("select public.fin_webhook_registrar('asaas', %s::jsonb)", (evento('PAYMENT_RECEIVED', 'pay_9', c4, 149.0, 'PIX'),))
    ok('rollback: webhook volta ao comportamento da 16 (integração desligada = ignorado)', r['status'] == 'ignorado', r)
    with A.conn(auto=True) as c: A.arq(c, M20)
    with A.conn(auto=True) as c: A.arq(c, M20)
    ok('reaplicar a 20 duas vezes funciona e volta desligado', q1("select (valor->>'emissao')::boolean from fin_config where chave='integracao'") is False and q1("select count(*) from fin_contas where tipo='asaas'") == 1)
    print(f"\n{A.R['ok']}/{A.R['tot']} testes do Asaas vinculado (banco) passaram")
    if A.R['falhas']: print('FALHAS:', *A.R['falhas'], sep='\n  '); sys.exit(1)

if __name__ == '__main__':
    main()
