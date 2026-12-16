"""Tabela de preços e regras comerciais (migração 20261217, REVISADA em 16/12/2026 com as regras confirmadas pelo Sid:
1x 99, 2x 149, matrícula 89, irmãos só no 2x 125/109,90, sem rematrícula anual). no Postgres LOCAL, só dados fictícios.

Uso: PGHOST=/tmp/pgz PGPORT=54329 python3 tests/db/test_precos.py
Aplica base presumida + 20261215 + 20261216 + 20261217 num banco descartável (zunart_precos).
"""
import json, os, sys, threading, uuid, datetime
import psycopg

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SB = os.path.join(RAIZ, 'supabase')
BASE = [os.path.join(SB, 'base-local', f) for f in ('00_supabase_stub.sql', '01_schema.sql', '02_deltas_producao_presumidos.sql')]
MIG = [os.path.join(SB, 'migrations', f) for f in ('20261215_financeiro_restrito_e_travas.sql', '20261216_financeiro_competencia.sql', '20261217_tabela_precos.sql')]
RB17 = os.path.join(SB, 'rollback', '20261217_tabela_precos.rollback.sql')
H, P, DB = os.environ.get('PGHOST', '/tmp/pgz'), os.environ.get('PGPORT', '54329'), 'zunart_precos'
ADMIN, ADMIN2, EQUIPE = 'admin@teste.local', 'admin2@teste.local', 'equipe@teste.local'

R = {'ok': 0, 'tot': 0, 'falhas': []}
def ok(nome, cond, extra=''):
    R['tot'] += 1; R['ok'] += bool(cond)
    if not cond: R['falhas'].append(nome)
    print(('PASSOU ' if cond else 'FALHOU ') + nome + (f' · {extra}' if (extra and not cond) else ''))

def conn(db=DB, auto=False): return psycopg.connect(host=H, port=P, user='postgres', dbname=db, autocommit=auto)
def como(c, email):
    c.execute('set local role authenticated')
    c.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({'email': email, 'role': 'authenticated'}),))
def faz(email, sql, args=()):
    with conn() as c:
        try:
            como(c, email); cur = c.execute(sql, args)
            r = cur.fetchall() if cur.description else cur.rowcount
            c.commit(); return ('ok', r)
        except psycopg.Error as e:
            c.rollback(); return ('erro', e.sqlstate, str(e).splitlines()[0])
def um(email, sql, args=()):
    r = faz(email, sql, args)
    if r[0] != 'ok': raise AssertionError(r)
    return r[1][0][0] if isinstance(r[1], list) and r[1] else r[1]
def q(sql, args=()):
    with conn(auto=True) as c:
        cur = c.execute(sql, args); return cur.fetchall() if cur.description else cur.rowcount
def q1(sql, args=()):
    r = q(sql, args); return r[0][0] if r else None
def J(x): return json.dumps(x, default=str)
def erro(r, cod): return r[0] == 'erro' and cod in r[2]

def calc(**p): return um(ADMIN, 'select public.fin_calcular_preco(%s::jsonb)', (J(p),))
def ultimo(item): return q1('select max(id) from fin_tabela_precos where item=%s', (item,))

def prepara():
    with conn('postgres', True) as c:
        c.execute(f'drop database if exists {DB} with (force)'); c.execute(f'create database {DB}')
    with conn(auto=True) as c:
        for f in BASE: c.execute(open(f, encoding='utf-8').read())
        c.execute("insert into equipe(email,nome,papel,ativo) values (%s,'Admin','admin',true),(%s,'Admin 2','admin',true),(%s,'Equipe','equipe',true)", (ADMIN, ADMIN2, EQUIPE))
        put = lambda t, i, d: c.execute('insert into dados(tabela,id,dados) values (%s,%s,%s)', (t, i, J(d)))
        put('config', 'taxaCartao', 8)          # valor existente em Ajustes: precisa ser preservado
        put('turmas', 't1', {'faixa': 'Fictícia', 'cap': '40'})
        for f in MIG: c.execute(open(f, encoding='utf-8').read())

def main():
    prepara()
    hoje = datetime.date.fromisoformat(str(q1('select public.fin_hoje()')))
    def anos_atras(n, dias=0):
        try: d = hoje.replace(year=hoje.year - n)
        except ValueError: d = hoje.replace(year=hoje.year - n, day=28)
        return (d + datetime.timedelta(days=dias)).isoformat()
    comp = hoje.isoformat()[:7]

    # ------------------------------------------------ valores iniciais e preservação
    tab = um(ADMIN, 'select public.fin_tabela_atual()')['itens']
    ok('tabela: acréscimo do cartão preserva o valor que já estava em Ajustes (R$ 8,00)', tab['acrescimo_cartao']['valor'] == 800, tab['acrescimo_cartao'])
    ok('tabela: matrícula R$ 89; irmão 2x: dois R$ 125, três R$ 109,90 (preço final)', tab['matricula']['valor'] == 8900 and tab['irmao_2x_dois']['valor'] == 12500 and tab['irmao_2x_tres']['valor'] == 10990)
    ok('tabela: sem rematrícula anual (item não existe)', 'rematricula' not in tab)
    ok('tabela: regra de irmão confirmada (sem configuração pendente)', 'regra_irmaos' not in um(ADMIN, 'select public.fin_tabela_atual()'))
    rodar = q("select count(*) from fin_tabela_precos")[0][0]
    with conn(auto=True) as c: c.execute(open(MIG[2], encoding='utf-8').read())
    ok('migração repetida não duplica valores', q1("select count(*) from fin_tabela_precos") == rodar)

    # ------------------------------------------------ faixas e frequências
    casos = [(1, 8, 9900), (2, 8, 14900), (1, 30, 9900), (2, 30, 14900), (1, 14, 9900), (2, 13, 14900)]
    for fq, idade, esperado in casos:
        r = calc(nasc=anos_atras(idade), freq=fq)
        ok(f'{fq}x com {idade} anos = {esperado/100:.0f} ({r["faixa"]})', r['valor_final'] == esperado and r['faixa'] == ('ate13' if idade <= 13 else '14mais'), r)
    # faixas com preços diferentes para provar que a faixa escolhe o item certo
    um(ADMIN, "select public.fin_salvar_preco('mens_2x_14mais', 17000, %s, 'novas', %s, 'teste')", (hoje, ultimo('mens_2x_14mais')))
    r = calc(nasc=anos_atras(14, 1), freq=2)
    ok('13 anos e 364 dias = até 13', r['faixa'] == 'ate13' and r['idade'] == 13 and r['valor_final'] == 14900, r)
    r = calc(nasc=anos_atras(14), freq=2)
    ok('no dia do aniversário de 14 = 14+', r['faixa'] == '14mais' and r['valor_final'] == 17000, r)
    r = calc(freq=1)
    ok('sem nascimento: sem preço e pede faixa manual', r['valor_final'] is None and any('faixa' in x for x in r['pendencias']), r)
    r = calc(freq=1, faixa='14mais')
    ok('sem nascimento + faixa escolhida = preço da faixa', r['valor_final'] == 9900 and r['faixa'] == '14mais', r)
    r = calc(nasc='2010-02-31', freq=1)
    ok('nascimento inválido: avisa e não quebra', r['nasc'] is None and any('inválida' in x for x in r['pendencias']), r)
    r = calc(nasc=(hoje + datetime.timedelta(days=3)).isoformat(), freq=1)
    ok('nascimento no futuro: ignorado com aviso', r['idade'] is None and any('futuro' in x for x in r['pendencias']), r)
    r = calc(nasc=anos_atras(9))
    ok('sem frequência: sem preço e pede 1x/2x', r['valor_final'] is None and any('1x ou 2x' in x for x in r['pendencias']), r)

    # ------------------------------------------------ regra de irmão (pura)
    rg = lambda pl, fq, n, n2, dois=12500, tres=10990: um(ADMIN, 'select public.fin_regra_irmao(%s,%s,%s,%s,%s,%s)', (pl, fq, n, n2, dois, tres))
    ok('plano 100 e irmão 125 = 100 (nunca aumenta)', rg(10000, 2, 2, 2)['valor_final'] == 10000)
    ok('2x 149 com um irmão = 125', rg(14900, 2, 2, 2)['valor_final'] == 12500)
    ok('2x 149 com dois irmãos (2+ no 2x) = 109,90', rg(14900, 2, 3, 3)['valor_final'] == 10990)
    ok('1x nunca ganha desconto de irmão', rg(9900, 1, 3, 2)['elegivel'] is False and rg(9900, 1, 3, 2)['valor_final'] == 9900)
    ok('dois no 1x e um no 2x: revisão (não adivinha)', rg(14900, 2, 3, 1)['pendente'] is True and rg(14900, 2, 3, 1)['valor_final'] == 14900)
    ok('4+ irmãos: revisão (sem regra automática)', rg(14900, 2, 4, 4)['pendente'] is True)
    ok('sem irmão: preço cheio', rg(14900, 2, 1, 1)['valor_final'] == 14900)
    ok('preço de irmão não configurado: preço cheio e pendência', rg(14900, 2, 2, 2, None)['pendente'] is True and rg(14900, 2, 2, 2, None)['valor_final'] == 14900)

    # ------------------------------------------------ alunos fictícios e irmãos
    def aluno(i, nome, tel, nasc=None, ativo=True, tel2=None):
        d = {'nome': nome, 'resp': 'Resp ' + nome, 'tel': tel, 'turma': 't1', 'ativo': 'TRUE' if ativo else 'FALSE'}
        if nasc: d['nasc'] = nasc
        if tel2: d['tel2'] = tel2
        q('insert into dados(tabela,id,dados) values (%s,%s,%s)', ('alunos', i, J(d)))
    aluno('a1', 'Ana Ficticia', '(11) 98888-0001', anos_atras(9))
    aluno('a2', 'Bia Ficticia', '11988880001', anos_atras(11))            # mesmo WhatsApp com outra máscara
    aluno('a3', 'Caio Ficticio', '(11) 97777-0003', anos_atras(7))         # irmão com telefone diferente
    aluno('a4', 'Duda Vizinha', '+55 11 98888-0001', anos_atras(10))      # mesmo contato, NÃO é irmã
    aluno('a5', 'Eli Antigo', '(11) 98888-0001', anos_atras(8), ativo=False)
    sug = faz(EQUIPE, "select aluno_id from public.zunart_sugerir_irmaos('(11) 98888-0001', 'a1')")
    ids = sorted(x[0] for x in sug[1]) if sug[0] == 'ok' else sug
    ok('mesmo WhatsApp (máscaras diferentes, +55) é sugerido; inativo não', ids == ['a2', 'a4'], ids)
    ok('sugestão nunca vincula sozinha', q1('select count(*) from fin_irmaos') == 0)
    ok('equipe pode informar o vínculo', faz(EQUIPE, "select public.zunart_vincular_irmaos('a1','a2')")[0] == 'ok')
    ok('equipe recusa: "não são irmãos"', faz(EQUIPE, "select public.zunart_recusar_irmaos('a1','a4')")[0] == 'ok')
    sug = [x[0] for x in faz(EQUIPE, "select aluno_id from public.zunart_sugerir_irmaos('(11) 98888-0001', 'a1')")[1]]
    ok('depois de recusado e vinculado, não sugere de novo', sug == [], sug)
    ok('vínculo manual com telefone diferente', faz(ADMIN, "select public.zunart_vincular_irmaos('a3','a2')")[0] == 'ok'
       and q1("select count(distinct grupo) from fin_irmaos where aluno_id in ('a1','a2','a3')") == 1)
    ok('mesmo contato sem parentesco fica fora do grupo', q1("select count(*) from fin_irmaos where aluno_id='a4'") == 0)
    ok('equipe vê os vínculos (sem preço)', len(faz(EQUIPE, 'select * from public.zunart_irmaos()')[1]) == 3)

    # ------------------------------------------------ preço com irmão e regra configurada
    q("update dados set dados = dados || '{\"freq\":\"2\"}' where tabela='alunos' and id in ('a1','a2')")
    q("update dados set dados = dados || '{\"freq\":\"1\"}' where tabela='alunos' and id = 'a3'")
    r = calc(aluno_id='a2', freq=2)
    ok('família de 3 (a1 2x, a2 2x, a3 1x): quem está no 2x paga R$ 109,90', r['valor_final'] == 10990 and r['irmao']['elegivel'], r)
    r = calc(aluno_id='a3', freq=1)
    ok('família de 3: quem está no 1x paga R$ 99', r['valor_final'] == 9900, r)
    r = calc(nasc=anos_atras(9), freq=2, irmaos_ids=['a1'])
    ok('matrícula nova escolhendo o irmão na tela entra na família (4 irmãos → revisão)', r['irmao']['pendente'] is True, r)
    r = calc(nasc=anos_atras(9), freq=2, irmaos_ids=['a4'])
    ok('matrícula nova com um irmão no 2x? a4 não tem frequência: dois irmãos → R$ 125', r['valor_final'] == 12500, r)
    ok('regra antiga de irmão não é mais editável', erro(faz(ADMIN, "select public.fin_salvar_config('regra_irmaos', '{\"planos\":\"2x\",\"quem\":\"todos\"}')"), 'ZUNART_FIN_DADO_INVALIDO'))

    # ------------------------------------------------ contratos: sugerido x negociado
    resp = um(ADMIN, "select public.fin_salvar_responsavel(%s::jsonb)", (J({'nome': 'Resp Ficticia', 'tel': '11988880001'}),))
    p2 = q1("select id from fin_planos where nome='Tabela 2x/semana'")
    base = lambda aid, **kw: {'aluno_id': aid, 'responsavel_id': resp, 'plano_id': p2, 'dia_venc': 10, 'inicio': comp, 'preco_origem': 'tabela', 'freq': 2, 'faixa': 'ate13', **kw}
    sem_just = faz(ADMIN, 'select public.fin_definir_contrato(%s::jsonb)', (J(base('a1', valor_negociado_centavos=11000, valor_sugerido_centavos=12000)),))
    ok('valor negociado sem justificativa é recusado', erro(sem_just, 'ZUNART_FIN_JUSTIFICATIVA'), sem_just)
    um(ADMIN, 'select public.fin_definir_contrato(%s::jsonb)', (J(base('a1', valor_negociado_centavos=11000, valor_sugerido_centavos=12000, ajuste_justificativa='combinado com a família', irmao_aplicado=True)),))
    ok('valor negociado com justificativa guarda o sugerido', q("select valor_negociado_centavos, valor_sugerido_centavos, ajuste_justificativa from fin_contratos where aluno_id='a1'")[0] == (11000, 12000, 'combinado com a família'))
    um(ADMIN, 'select public.fin_definir_contrato(%s::jsonb)', (J(base('a2', valor_negociado_centavos=12000, valor_sugerido_centavos=12000, irmao_aplicado=True)),))
    um(ADMIN, 'select public.fin_definir_contrato(%s::jsonb)', (J(base('a3', valor_negociado_centavos=15000, valor_sugerido_centavos=15000)),))

    # prévia: desconto antigo de irmãos ligado NÃO soma com o preço de irmão da tabela
    um(ADMIN, "select public.fin_salvar_config('desconto_irmaos', '{\"ativo\":true,\"tipo\":\"pct\",\"valor\":10,\"a_partir_do\":1}')")
    pv = {r[0]: r[1] for r in um(ADMIN, "select jsonb_agg(jsonb_build_array(aluno_id, valor_final_centavos)) from public.fin_previa_mes(%s)", (comp,))}
    ok('sem desconto acumulado: prévia usa o valor do contrato da tabela', pv.get('a2') == 12000 and pv.get('a1') == 11000, pv)
    um(ADMIN, "select public.fin_salvar_config('desconto_irmaos', '{\"ativo\":false,\"tipo\":\"pct\",\"valor\":0,\"a_partir_do\":2}')")
    g = um(ADMIN, 'select public.fin_gerar_mes(%s)', (comp,))
    ok('gera as mensalidades do mês', g['criadas'] == 3, g)

    # ------------------------------------------------ mudança de preço não altera histórico
    antes = q("select id, valor_final_centavos from fin_cobrancas where tipo='mensalidade' order by id")
    ult = ultimo('mens_2x_ate13')
    ok('vigência no passado é recusada', erro(faz(ADMIN, "select public.fin_salvar_preco('mens_2x_ate13', 16000, %s, 'novas', %s, null)", (hoje - datetime.timedelta(days=1), ult)), 'ZUNART_FIN_DADO_INVALIDO'))
    futuro = (hoje + datetime.timedelta(days=40)).isoformat()
    um(ADMIN, "select public.fin_salvar_preco('mens_2x_ate13', 16000, %s, 'revisao', %s, 'reajuste de fevereiro')", (futuro, ult))
    ok('reajuste futuro não muda cobranças já geradas', antes == q("select id, valor_final_centavos from fin_cobrancas where tipo='mensalidade' order by id"))
    ok('reajuste futuro: hoje continua 149, depois 160', calc(nasc=anos_atras(9), freq=2)['valor_final'] == 14900
       and calc(nasc=anos_atras(9), freq=2, data=futuro)['valor_final'] == 16000)
    h = q("select valor_anterior_centavos, valor_centavos, aplicacao, criado_por from fin_tabela_precos where id=(select max(id) from fin_tabela_precos where item='mens_2x_ate13')")[0]
    ok('histórico: anterior, novo, aplicação e quem alterou', h == (14900, 16000, 'revisao', ADMIN), h)
    ok('histórico não pode ser editado', erro(faz(ADMIN, "update fin_tabela_precos set valor_centavos=1"), '') and q1("select count(*) from fin_tabela_precos where valor_centavos=1") == 0)
    with conn(auto=True) as c:
        try: c.execute('delete from fin_tabela_precos'); apagou = True
        except psycopg.Error: apagou = False
    ok('histórico não pode ser apagado (nem pelo dono do banco)', not apagou)
    ok('contratos existentes não mudaram com o reajuste', q1("select valor_negociado_centavos from fin_contratos where aluno_id='a3' and fim is null") == 15000)

    # aplicar a contratos selecionados: prévia, depois confirmação
    prox = q1("select public.fin_comp_add(%s, 2)", (comp,))
    pv = um(ADMIN, "select public.fin_aplicar_tabela(array['a3','a1'], %s, false)", (prox,))
    d = {x['aluno_id']: x for x in pv}
    ok('prévia mostra antes/depois e não grava', d['a3']['antes'] == 15000 and d['a3']['depois'] == 10990 and not d['a3']['aplicado']
       and q1("select count(*) from fin_contratos where aluno_id='a3'") == 1, d)
    ok('prévia sinaliza valor negociado', d['a1']['negociado'] is True)
    um(ADMIN, "select public.fin_aplicar_tabela(array['a3'], %s, true)", (prox,))
    ok('aplicado só ao selecionado, a partir do mês escolhido', q("select valor_negociado_centavos, inicio from fin_contratos where aluno_id='a3' and fim is null")[0] == (10990, prox)
       and q1("select valor_negociado_centavos from fin_contratos where aluno_id='a1' and fim is null") == 11000)
    ok('aplicar no mês atual é recusado', erro(faz(ADMIN, "select public.fin_aplicar_tabela(array['a2'], %s, true)", (comp,)), 'ZUNART_FIN_DADO_INVALIDO'))

    # ------------------------------------------------ taxa de matrícula
    m1 = um(ADMIN, "select public.fin_cobrar_taxa('a1','matricula','2026-12-16',false,null)")
    m1b = um(ADMIN, "select public.fin_cobrar_taxa('a1','matricula','2026-12-16',false,null)")
    ok('matrícula: registro próprio de R$ 89', m1['valor'] == 8900 and q1("select tipo from fin_cobrancas where id=%s", (m1['cobranca_id'],)) == 'matricula')
    ok('matrícula: repetir a confirmação não duplica', m1b['repetida'] and m1b['cobranca_id'] == m1['cobranca_id']
       and q1("select count(*) from fin_cobrancas where aluno_id='a1' and tipo='matricula'") == 1)
    res = []
    def corrida(): res.append(faz(ADMIN2, "select public.fin_cobrar_taxa('a2','matricula','2026-12-16',false,null)"))
    th = [threading.Thread(target=corrida) for _ in range(4)]; [t.start() for t in th]; [t.join() for t in th]
    ok('matrícula: 4 toques ao mesmo tempo = 1 cobrança', all(x[0] == 'ok' for x in res) and q1("select count(*) from fin_cobrancas where aluno_id='a2' and tipo='matricula'") == 1, res)
    def receber(cid, v, forma='pix', acres=None):
        p = {'idem_chave': 'p-' + uuid.uuid4().hex, 'data': hoje, 'forma': forma, 'valor_bruto_centavos': v, 'alocacoes': [{'cobranca_id': cid, 'valor_centavos': v}]}
        if acres: p['acrescimos'] = [{'cobranca_id': cid, 'valor_centavos': acres, 'motivo': 'acréscimo do cartão (pago pelo responsável)'}]
        return faz(ADMIN, 'select public.fin_receber(%s::jsonb)', (J(p),))
    receber(m1['cobranca_id'], 3900)
    ok('matrícula parcial: fica parcial com saldo 50', q("select situacao, saldo_centavos from fin_cobrancas_v where id=%s", (m1['cobranca_id'],))[0] == ('parcial', 5000))
    receber(m1['cobranca_id'], 5000)
    ok('matrícula paga', um(ADMIN, "select public.fin_cobrar_taxa('a1','matricula','2026-12-16',false,null)")['situacao'] == 'paga')
    ok('isenção sem justificativa é recusada', erro(faz(ADMIN, "select public.fin_cobrar_taxa('a3','matricula','x',true,'')"), 'ZUNART_FIN_JUSTIFICATIVA'))
    ise = um(ADMIN, "select public.fin_cobrar_taxa('a3','matricula','x',true,'bolsa social')")
    ok('matrícula isenta com justificativa', q("select situacao from fin_cobrancas_v where id=%s", (ise['cobranca_id'],))[0][0] == 'isenta')
    ok('rematrícula anual não existe: recusa com aviso claro', erro(faz(ADMIN, "select public.fin_cobrar_taxa('a1','rematricula','2027',false,null)"), 'ZUNART_FIN_DADO_INVALIDO'))
    z = um(ADMIN, "select public.fin_cobrar_taxa('a1','matricula','retorno:2027-03-01',false,null)")
    ok('retorno (outra referência) gera nova matrícula própria', not z['repetida'] and z['valor'] == 8900)
    um(ADMIN, "select public.fin_salvar_preco('matricula', 0, %s, 'novas', %s, 'teste zero')", (hoje, ultimo('matricula')))
    z0 = um(ADMIN, "select public.fin_cobrar_taxa('a1','matricula','teste-zero',false,null)")
    ok('preço configurado com zero ≠ não configurado: cobrança de R$ 0 já quitada', z0['valor'] == 0 and q1("select situacao from fin_cobrancas_v where id=%s", (z0['cobranca_id'],)) == 'paga')
    um(ADMIN, "select public.fin_salvar_preco('matricula', 8900, %s, 'novas', %s, 'volta ao valor')", (hoje, ultimo('matricula')))

    # ------------------------------------------------ acréscimo do cartão
    mens = q1("select id from fin_cobrancas where aluno_id='a2' and tipo='mensalidade'")
    r = receber(mens, 12750, 'credito', 750)
    ok('cartão: mensalidade 120 + acréscimo 7,50 = 127,50', r[0] == 'ok' and q("select valor_original_centavos, acrescimo_centavos, valor_final_centavos, situacao from fin_cobrancas_v where id=%s", (mens,))[0] == (12000, 750, 12750, 'paga'), r)
    pag = q("select valor_bruto_centavos, taxa_centavos from fin_pagamentos where id=(%s)", (r[1][0][0]['pagamento_id'],))[0]
    ok('acréscimo do responsável separado da tarifa do banco (taxa_centavos)', pag == (12750, 0), pag)
    mens3 = q1("select id from fin_cobrancas where aluno_id='a3' and tipo='mensalidade'")
    receber(mens3, 15000, 'pix')
    ok('Pix: sem acréscimo', q1("select acrescimo_centavos from fin_cobrancas where id=%s", (mens3,)) == 0)
    ok('modo do acréscimo: por aluno ou por transação', faz(ADMIN, "select public.fin_salvar_config('acrescimo_cartao','{\"modo\":\"por_aluno\"}')")[0] == 'ok'
       and erro(faz(ADMIN, "select public.fin_salvar_config('acrescimo_cartao','{\"modo\":\"sempre\"}')"), 'ZUNART_FIN_DADO_INVALIDO'))
    # cobrança familiar: um recebimento quita duas cobranças com um acréscimo (por transação)
    fa = um(ADMIN, "select public.fin_cobrar_taxa('a2','matricula','2026-12-16',false,null)")['cobranca_id']
    m1x = q1("select id from fin_cobrancas where aluno_id='a1' and tipo='mensalidade'")
    p = {'idem_chave': 'fam-' + uuid.uuid4().hex, 'data': hoje, 'forma': 'credito', 'valor_bruto_centavos': 8900 + 11000 + 750,
         'alocacoes': [{'cobranca_id': fa, 'valor_centavos': 8900}, {'cobranca_id': m1x, 'valor_centavos': 11750}],
         'acrescimos': [{'cobranca_id': m1x, 'valor_centavos': 750, 'motivo': 'acréscimo do cartão (por transação)'}]}
    r = faz(ADMIN, 'select public.fin_receber(%s::jsonb)', (J(p),))
    ok('cobrança familiar: um recebimento, duas cobranças, um acréscimo', r[0] == 'ok' and
       q("select situacao from fin_cobrancas_v where id in (%s,%s)", (fa, m1x)) == [('paga',), ('paga',)], r)

    # ------------------------------------------------ alertas: 14 anos, saída de irmão
    aluno('a6', 'Fabi Quase14', '(11) 96666-0006', anos_atras(14))
    um(ADMIN, 'select public.fin_definir_contrato(%s::jsonb)', (J(base('a6', valor_negociado_centavos=15000, valor_sugerido_centavos=15000, faixa='ate13')),))
    pend = um(ADMIN, 'select public.fin_pendencias_preco()')
    ok('aluno que fez 14: sem alerta fora de fevereiro (revisão de faixa só em fevereiro, nada no aniversário)', not any(x['aluno_id'] == 'a6' for x in pend) if hoje.month != 2 else any(x['tipo'] == 'faixa_revisao' and x['aluno_id'] == 'a6' for x in pend))
    ok('alerta não muda o contrato', q1("select valor_negociado_centavos from fin_contratos where aluno_id='a6'") == 15000)
    q("update dados set dados = dados || '{\"ativo\":\"FALSE\"}' where tabela='alunos' and id in ('a1','a3')")
    pend = um(ADMIN, 'select public.fin_pendencias_preco()')
    ok('saída de irmão: pendência para revisar o benefício do que ficou (com antes/depois)', any(x['tipo'] == 'irmao_revisar' and x['aluno_id'] == 'a2' and x['depois'] == 14900 for x in pend), pend)
    ok('saída de irmão não reajusta nada sozinho', q1("select valor_negociado_centavos from fin_contratos where aluno_id='a2' and fim is null") == 12000)
    ok('nenhuma pendência de "regra indefinida" (regra confirmada)', not any(x['tipo'] == 'regra_irmaos_pendente' for x in pend))

    # ------------------------------------------------ concorrência entre dois admins
    ult = ultimo('irmao_2x_dois')
    r1 = faz(ADMIN, "select public.fin_salvar_preco('irmao_2x_dois', 12000, %s, 'novas', %s, null)", (hoje, ult))
    r2 = faz(ADMIN2, "select public.fin_salvar_preco('irmao_2x_dois', 11000, %s, 'novas', %s, null)", (hoje, ult))
    ok('dois admins editando o mesmo preço: o segundo é avisado (não sobrescreve)', r1[0] == 'ok' and erro(r2, 'ZUNART_FIN_CONFLITO'), (r1, r2))
    ok('valor final é o do primeiro', calc(freq=2, faixa='ate13')['preco_irmao_dois'] == 12000)

    # ------------------------------------------------ permissões da equipe (no banco)
    ok('equipe não lê a tabela de preços', faz(EQUIPE, 'select count(*) from fin_tabela_precos')[1][0][0] == 0)
    ok('equipe não calcula preço', erro(faz(EQUIPE, "select public.fin_calcular_preco('{\"freq\":1,\"faixa\":\"ate13\"}')"), 'SEM_PERMISSAO'))
    ok('equipe não abre a tabela', erro(faz(EQUIPE, 'select public.fin_tabela_atual()'), 'SEM_PERMISSAO'))
    ok('equipe não altera preço', erro(faz(EQUIPE, "select public.fin_salvar_preco('irmao_2x_dois', 1, %s, 'novas', null, null)", (hoje,)), 'SEM_PERMISSAO'))
    ok('equipe não cria taxa de matrícula', erro(faz(EQUIPE, "select public.fin_cobrar_taxa('a2','matricula','z',false,null)"), 'SEM_PERMISSAO'))
    ok('equipe não vê pendências comerciais', erro(faz(EQUIPE, 'select public.fin_pendencias_preco()'), 'SEM_PERMISSAO'))
    ok('equipe não lê a taxa do cartão de Ajustes', faz(EQUIPE, "select count(*) from dados where tabela='config' and id='taxaCartao'")[1][0][0] == 0)
    ok('admin lê a taxa do cartão de Ajustes', faz(ADMIN, "select count(*) from dados where tabela='config' and id='taxaCartao'")[1][0][0] == 1)
    ok('equipe não chama a função interna de preço', faz(EQUIPE, "select public.fin_preco_item('irmao_2x_dois', current_date)")[0] == 'erro')
    with conn() as c:
        c.execute('set local role anon')
        try: c.execute("select public.zunart_sugerir_irmaos('11988880001', null)"); anon = True
        except psycopg.Error: anon = False
    ok('anônimo não sugere irmãos', not anon)

    # ------------------------------------------------ rollback e reaplicação
    snap = q("select count(*) from fin_cobrancas")[0][0]
    with conn(auto=True) as c: c.execute(open(RB17, encoding='utf-8').read())
    ok('rollback: tabelas novas arquivadas, cobranças intactas', q1("select to_regclass('public.fin_tabela_precos')") is None
       and q1("select count(*) from fin_cobrancas") == snap and q1("select count(*) from pg_namespace where nspname like 'fin_arquivo_precos%%'") == 1)
    ok('rollback: taxa do cartão volta a ser legível como antes', q1("select public.zunart_config_restrita('config','taxaCartao')") is False)
    with conn(auto=True) as c: c.execute(open(MIG[2], encoding='utf-8').read())
    ok('reaplicação depois do rollback funciona', um(ADMIN, 'select public.fin_tabela_atual()')['itens']['irmao_2x_dois']['configurado'])

    print(f"\n{R['ok']}/{R['tot']} testes da tabela de preços passaram")
    if R['falhas']: print('FALHAS:', *R['falhas'], sep='\n  '); sys.exit(1)

if __name__ == '__main__':
    main()
